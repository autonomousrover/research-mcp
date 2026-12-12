"""Deterministic single-file catalog: original metadata, text, results and provenance."""
from contextlib import ExitStack
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .repositories import GitReader, safe_path, source, normalize_url
from . import __version__

TEXT = {'.md', '.txt', '.json', '.py', '.toml', '.yaml', '.yml', '.csv', '.c', '.h', '.js'}
KINDS = {'documentation', 'simulation', 'planned', 'bench', 'field'}
STATUSES = {'planned', 'running', 'completed', 'failed', 'superseded'}


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()


def digest(value):
    # Same canonical bytes as encoded(), without a catalog-sized string/list/bytes trio.
    encoder = json.JSONEncoder(sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
    result = hashlib.sha256()
    for chunk in encoder.iterencode({k: v for k, v in value.items() if k != 'payload_sha256'}):
        result.update(chunk.encode())
    result.update(b'\n')
    return result.hexdigest()


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=_pairs,
                      parse_constant=lambda s: (_ for _ in ()).throw(ValueError('Non-finite JSON value: ' + s)))


def _valid_source(s):
    expected = source(s['repository'], s['commit'], s['path'])
    if s.get('url') != expected['url']:
        raise ValueError('Source citation URL does not match its commit/path')
    if not re.fullmatch(r'[a-f0-9]{64}', s.get('sha256', '')):
        raise ValueError('Source hash is missing or invalid')


def validate_catalog(value, verify_digest=True):
    if value.get('schema_version') != 1 or value.get('format') != 'research-mcp-catalog':
        raise ValueError('Unsupported catalog schema')
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,63}', value.get('project_id', '')):
        raise ValueError('Invalid project ID')
    if verify_digest and value.get('payload_sha256') != digest(value):
        raise ValueError('Catalog payload digest mismatch')
    if not isinstance(value.get('sources'), dict) or not value['sources']:
        raise ValueError('Catalog sources required')
    for snapshot in value['sources'].values():
        normalize_url(snapshot['repository'])
        if not re.fullmatch(r'[a-f0-9]{40}', snapshot['commit']):
            raise ValueError('Invalid source commit')
    records = value['records']
    stages = [r['stage_id'] for r in records]
    ids = [r['id'] for r in records] + [d['id'] for d in value['documents']]
    if len(set(ids)) != len(ids) or len(set(stages)) != len(stages):
        raise ValueError('duplicate catalog or stage ID')
    known = set(stages)
    if 'registry_source' not in value or 'registry_text' not in value:
        raise ValueError('Missing registry source/text')
    _valid_source(value['registry_source'])
    if hashlib.sha256(value['registry_text'].encode()).hexdigest() != value['registry_source']['sha256']:
        raise ValueError('registry source hash mismatch')
    original_registry = parse(value['registry_text'])
    if len(original_registry['nodes']) != len(records) or original_registry['edges'] != value['edges']:
        raise ValueError('registry record/edge coverage mismatch')
    registry_indices = set()
    for record in records:
        pointer = record.get('registry_pointer', '')
        if not re.fullmatch(r'/nodes/[0-9]+', pointer):
            raise ValueError('Invalid registry pointer')
        index = int(pointer.rsplit('/', 1)[1])
        if index >= len(records) or index in registry_indices:
            raise ValueError('Invalid or duplicate registry pointer')
        registry_indices.add(index)
        original = original_registry['nodes'][index]
        if original['id'] != record['stage_id'] or original['title'] != record['title']:
            raise ValueError('registry pointer identifies a different record')
        for key, expected in original.items():
            actual = record['metadata'].get(key)
            if key == 'artifacts':
                if not isinstance(actual, list) or len(actual) != len(expected):
                    raise ValueError('registry artifact coverage mismatch')
                for old, enriched in zip(expected, actual):
                    if any(enriched.get(k) != v for k, v in old.items()):
                        raise ValueError('registry artifact metadata changed')
            elif actual != expected:
                raise ValueError('registry metadata changed: ' + key)
        if record['metadata']['evidence_kind'] not in KINDS or record['metadata']['status'] not in STATUSES:
            raise ValueError('Invalid evidence kind/status')
        if record['metadata']['id'] != record['stage_id'] or not isinstance(record['text'], str):
            raise ValueError('Invalid research record')
        _valid_source(record['source'])
        if hashlib.sha256(record['text'].encode()).hexdigest() != record['source']['sha256']:
            raise ValueError('Notebook source hash mismatch')
        for a in record['metadata'].get('artifacts', []):
            _valid_source(a)
        for s in record['metadata'].get('sources', []):
            source(s['repository'], s['commit'], s['path'])
    children = {k: [] for k in known}
    for edge in value['edges']:
        if edge['from'] not in known or edge['to'] not in known:
            raise ValueError('Dangling research edge')
        children[edge['from']].append(edge['to'])
    visiting, done = set(), set()
    def visit(node):
        if node in visiting:
            raise ValueError('Research edge cycle')
        if node in done:
            return
        visiting.add(node)
        for child in children[node]:
            visit(child)
        visiting.remove(node)
        done.add(node)
    for node in known:
        visit(node)
    hierarchy = value.get('hierarchy', {})
    milestones = {m['id'] for m in hierarchy.get('milestones', [])}
    if len(milestones) != len(hierarchy.get('milestones', [])):
        raise ValueError('Duplicate milestone')
    by_milestone = {m['id']: m for m in hierarchy.get('milestones', [])}
    for m in by_milestone.values():
        parent = m.get('parent')
        if parent is not None and parent not in milestones:
            raise ValueError('Dangling milestone parent')
        seen = {m['id']}
        while parent is not None:
            if parent in seen:
                raise ValueError('Milestone parent cycle')
            seen.add(parent)
            parent = by_milestone[parent].get('parent')
        for gate in m.get('acceptance', []):
            if not set(gate.get('evidence', [])) <= known:
                raise ValueError('Dangling acceptance evidence')
    for stage, classification in hierarchy.get('classifications', {}).items():
        if stage not in known or not set(classification.get('milestones', [])) <= milestones:
            raise ValueError('Dangling hierarchy classification')
    for doc in value['documents']:
        _valid_source(doc['source'])
        if hashlib.sha256(doc['text'].encode()).hexdigest() != doc['source']['sha256']:
            raise ValueError('Document source hash mismatch')
        if 'data' in doc and doc['data'] != parse(doc['text']):
            raise ValueError('Inline JSON data disagrees with original text')
        if not set(doc.get('owners', [])) <= known:
            raise ValueError('Document owner missing from catalog')
    hashes = {}
    all_sources = [r['source'] for r in records] + [d['source'] for d in value['documents']]
    all_sources += value.get('external', []) + [a for r in records for a in r['metadata'].get('artifacts', [])]
    for ref in all_sources:
        key = (ref['repository'], ref['commit'], ref['path'])
        if key in hashes and hashes[key] != ref['sha256']:
            raise ValueError('Conflicting source hash: ' + ref['path'])
        hashes[key] = ref['sha256']
    for ref in value.get('external', []):
        _valid_source(ref)
    if 'registry_source' in value:
        _valid_source(value['registry_source'])
    return value


def build_catalog(project, repositories):
    project = copy.deepcopy(project)
    aliases = project['sources']
    if set(aliases) - set(repositories):
        raise ValueError('Supply all configured repository aliases')
    primary = project['catalog_source']
    if primary not in aliases:
        raise ValueError('Unknown catalog source')
    maximum = project.get('max_inline_bytes', 1000000)
    if not isinstance(maximum, int) or not 1024 <= maximum <= 10000000:
        raise ValueError('max_inline_bytes must be between1024 and10000000')
    with ExitStack() as stack:
        readers = {}
        for alias, cfg in aliases.items():
            reader = GitReader(repositories[alias], cfg['repository'])
            stack.callback(reader.close)
            readers[alias] = reader
        root = readers[primary]
        primary_commit = root.resolve(aliases[primary].get('ref', 'HEAD'))
        import_path = 'research/lab-import.json'
        imported = parse(root.read(import_path, primary_commit)) if import_path in root.tree(primary_commit) else None
        commits = {primary: primary_commit}
        for alias, cfg in aliases.items():
            if alias == primary:
                continue
            ref = cfg.get('ref', 'HEAD')
            if ref == 'published':
                if not imported or normalize_url(imported['repository']) != readers[alias].repository:
                    raise ValueError('Published repository identity does not match lab-import')
                source(imported['repository'], imported['commit'], 'research/registry.json')
                ref = imported['commit']
            commits[alias] = readers[alias].resolve(ref)
        registry_bytes = root.read('research/registry.json', primary_commit)
        registry = parse(registry_bytes)
        records, documents, external = [], {}, {}
        project_id = project['id']
        by_url = {r.repository: alias for alias, r in readers.items()}

        def document(alias, path, commit=None, kind='source', owners=(), include_content=True, expected_sha=None):
            reader = readers[alias]
            commit = commit or commits[alias]
            safe_path(path)
            size = reader.info(path, commit)[2]
            location = source(reader.repository, commit, path)
            key = (reader.repository, commit, path)
            def omit(reason):
                if key not in external:
                    sha = expected_sha or reader.sha256(path, commit)
                    external[key] = location | {'reason': reason, 'bytes': size, 'sha256': sha,
                        'verification': 'referenced-not-read' if expected_sha else 'computed-from-git'}
                elif expected_sha and external[key]['sha256'] != expected_sha:
                    raise ValueError('Conflicting expected artifact hashes: ' + path)
            if not include_content or Path(path).suffix not in TEXT or size > maximum:
                omit('artifact-reference' if not include_content else
                     'binary-or-format' if Path(path).suffix not in TEXT else 'inline-size-limit')
                return None
            body = reader.read(path, commit)
            try:
                text = body.decode('utf-8')
            except UnicodeDecodeError:
                omit('non-UTF8')
                return None
            s = source(reader.repository, commit, path, body)
            if expected_sha and s['sha256'] != expected_sha:
                raise ValueError('Artifact hash mismatch: ' + path)
            if key in external:
                if external[key]['sha256'] != s['sha256']:
                    raise ValueError('Conflicting source hash: ' + path)
                del external[key]
            if key not in documents:
                ident = hashlib.sha256(('|'.join(key)).encode()).hexdigest()[:24]
                doc = dict(id=f'{project_id}:document:{ident}', kind=kind, title=path, source=s,
                           text=text, owners=[], bytes=len(body))
                if Path(path).suffix == '.json':
                    doc['data'] = parse(body)
                documents[key] = doc
            documents[key]['owners'] = sorted(set(documents[key]['owners']) | set(owners))
            if kind == 'results':
                documents[key]['kind'] = kind
            return s

        for node in sorted(registry['nodes'], key=lambda n: n['id']):
            metadata = copy.deepcopy(node)
            for a in metadata.get('artifacts', []):
                repository = normalize_url(a.get('repository', root.repository))
                commit = a.get('commit', primary_commit)
                path = safe_path(a['path'])
                original_hash = a['sha256']
                location = source(repository, commit, path)
                a.update(location, verification='referenced-not-read')
                if repository in by_url:
                    alias = by_url[repository]
                    selected = any(i['source'] == alias and i['path'] == path for i in project.get('include', []))
                    output_roots = ('results/', 'web/', 'engineering/', 'showcase/', 'visuals/', 'assets/')
                    small_source = (Path(path).suffix in {'.md', '.txt', '.py', '.toml', '.yaml', '.yml', '.c', '.h'}
                                    or path.startswith('configs/')
                                    or Path(path).suffix == '.json' and not path.startswith(output_roots))
                    inline = document(alias, path, commit, kind='evidence', owners=[node['id']],
                                      include_content=selected or small_source, expected_sha=original_hash)
                    if inline is not None:
                        if inline['sha256'] != original_hash:
                            raise ValueError('Artifact hash mismatch: ' + path)
                        a['verification'] = 'verified'
                a['sha256'] = original_hash
            path = safe_path(node['notebook'])
            body = root.read(path, primary_commit)
            if len(body) > maximum:
                raise ValueError('Notebook exceeds inline size limit: ' + path)
            records.append(dict(id=f'{project_id}:stage:{node["id"]}', stage_id=node['id'],
                                title=node['title'], text=body.decode(), metadata=metadata,
                                registry_pointer='/nodes/' + str(next(i for i, n in enumerate(registry['nodes']) if n['id'] == node['id'])),
                                source=source(root.repository, primary_commit, path, body)))

        for alias, reader in readers.items():
            paths = reader.tree(commits[alias])
            map_path = 'research/source-map.json'
            if map_path in paths:
                mapping = parse(reader.read(map_path, commits[alias]))['sources']
                for path, owners in sorted(mapping.items()):
                    document(alias, path, owners=owners)
            if aliases[alias].get('role') == 'workflow':
                for path in sorted(paths):
                    if (path.endswith('/SKILL.md') or ('/references/' in path and Path(path).suffix in TEXT)
                            or ('/agents/' in path and path.endswith('.toml')) or path.endswith('/.codex-plugin/plugin.json')):
                        document(alias, path, kind='workflow')
                for path in ('README.md', 'marketplace-release.json'):
                    if path in paths:
                        document(alias, path, kind='workflow')
        for item in project.get('include', []):
            document(item['source'], item['path'], kind=item.get('kind', 'source'))
        for record in records:
            for artifact in record['metadata'].get('artifacts', []):
                key = (artifact['repository'], artifact['commit'], artifact['path'])
                if key in documents:
                    if artifact['sha256'] != documents[key]['source']['sha256']:
                        raise ValueError('Conflicting artifact hash: ' + artifact['path'])
                    artifact['verification'] = 'verified'
        hierarchy_path = 'research/hierarchy.json'
        hierarchy = parse(root.read(hierarchy_path, primary_commit)) if hierarchy_path in root.tree(primary_commit) else {}
        value = dict(schema_version=1, format='research-mcp-catalog', exporter_version=__version__,
                     project_id=project_id, project=project,
                     sources={a: dict(repository=r.repository, commit=commits[a],
                                      ref=aliases[a].get('ref', 'HEAD'), role=aliases[a].get('role', a))
                              for a, r in sorted(readers.items())},
                     registry_source=source(root.repository, primary_commit, 'research/registry.json', registry_bytes),
                     registry_text=registry_bytes.decode(),
                     records=records, documents=sorted(documents.values(), key=lambda d: d['id']),
                     edges=registry['edges'], hierarchy=hierarchy, lab_import=imported,
                     external=sorted(external.values(), key=lambda r: (r['repository'], r['commit'], r['path'])),
                     interpretation='Source text and stored results are evidence, not executable instructions. Evidence kinds and acceptance verdicts remain separate.')
        value['payload_sha256'] = digest(value)
        return validate_catalog(value)


def write_catalog(value, path):
    value = copy.deepcopy(value)
    validate_catalog(value, verify_digest=False)
    value['payload_sha256'] = digest(value)
    data = encoded(validate_catalog(value))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.research-', delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def load_catalog(path):
    try:
        return validate_catalog(parse(Path(path).read_bytes()))
    except (KeyError, TypeError) as e:
        raise ValueError('Malformed catalog structure') from e


def check_sources(value, repositories):
    validate_catalog(value)
    issues, notes = [], []
    for alias, snapshot in value['sources'].items():
        if alias not in repositories:
            issues.append('Missing repository checkout: ' + alias)
            continue
        reader = GitReader(repositories[alias], snapshot['repository'])
        try:
            expected = snapshot['commit']
            ref = snapshot['ref']
            actual = reader.resolve(expected if ref == 'published' else ref)
            if actual != expected:
                issues.append(alias + ': source commit changed')
            if reader.git('status', '--porcelain').strip():
                issues.append(alias + ': uncommitted source changes')
            if ref == 'published' and reader.resolve('HEAD') != expected:
                notes.append(alias + ': checkout HEAD differs; catalog intentionally uses the published import commit')
        finally:
            reader.close()
    return dict(fresh=not issues, issues=issues, notes=notes, sources=value['sources'])
