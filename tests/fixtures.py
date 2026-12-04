import hashlib
import json
from pathlib import Path
import subprocess


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def put(root, path, value):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value) + '\n' if not isinstance(value, str) else value)


def commit(root, message='fixture'):
    git(root, 'add', '.')
    git(root, 'commit', '-qm', message)
    return git(root, 'rev-parse', 'HEAD')


def fixture(directory):
    root = Path(directory)
    urls = {k: 'https://github.com/example/research-' + k for k in ('docs', 'lab', 'workflow')}
    repos = {}
    for alias, url in urls.items():
        p = root / alias
        p.mkdir()
        git(p, 'init', '-q', '-b', 'main')
        git(p, 'config', 'user.name', 'Test')
        git(p, 'config', 'user.email', 'test@example.invalid')
        git(p, 'remote', 'add', 'origin', url)
        repos[alias] = p
    lab = repos['lab']
    put(lab, 'inputs.json', {'battery_wh': 5.032, 'wake_wh': 7.836})
    put(lab, 'notes/battery.md', '# Battery\nThe high-sleep brain battery cannot fund a Pi boot.\n')
    initial = commit(lab)
    origin = {'repository': urls['lab'], 'commit': initial, 'path': 'inputs.json',
              'sha256': hashlib.sha256((lab / 'inputs.json').read_bytes()).hexdigest()}
    node = dict(id='pi-test-001', title='Raspberry Pi battery wake threshold', stage='simulation',
                status='completed', evidence_kind='simulation', question='Can the battery boot the Pi?',
                outcome='A high-sleep pack cannot fund the protected wake allowance.',
                next_steps='Measure whole-board power before hardware acceptance.',
                notebook='research/notebooks/pi-test-001.md', sources=[{k: v for k, v in origin.items() if k != 'sha256'}],
                artifacts=[origin], software=[], parts=[], metadata_notes='Assumed loads.')
    put(lab, node['notebook'], '# Pi result\n## Limitations\nSimulation, not measured hardware.\n')
    put(lab, 'research/registry.json', {'schema_version': 1, 'nodes': [node], 'edges': []})
    put(lab, 'research/source-map.json', {'schema_version': 1, 'sources': {'notes/battery.md': ['pi-test-001']}})
    put(lab, 'results/summary.json', {'high_sleep': {'distance_m': 0, 'wake_wh': 7.836}})
    published = commit(lab)
    docs = repos['docs']
    old = dict(node, id='old-policy', title='Old superseded Pi policy', status='superseded',
               notebook='research/notebooks/old-policy.md', outcome='Old proposal replaced by bounded sessions.')
    put(docs, node['notebook'], '# Pi result\n## Limitations\nSimulation, not measured hardware.\n')
    put(docs, old['notebook'], '# Earlier policy\nSuperseded but retained for comparison.\n')
    put(docs, 'research/registry.json', {'schema_version': 1, 'nodes': [node, old],
        'edges': [{'from': 'old-policy', 'to': 'pi-test-001', 'relation': 'superseded_by', 'rationale': 'New test'}]})
    put(docs, 'research/hierarchy.json', {'schema_version': 1, 'milestones': [
        {'id': 'power', 'title': 'Power system', 'acceptance': [
            {'id': 'bench', 'verdict': 'pending', 'evidence': [], 'criterion': 'Measure physical performance'}]}],
        'classifications': {n: {'kind': 'evidence', 'milestones': ['power']} for n in ('pi-test-001', 'old-policy')}})
    put(docs, 'research/lab-import.json', {'schema_version': 1, 'repository': urls['lab'],
                                        'commit': published, 'node_ids': [node['id']]})
    commit(docs)
    put(repos['workflow'], 'plugins/research-workflow/skills/example/SKILL.md',
        '---\nname: example\ndescription: Example workflow.\n---\nPreserve failed experiments and assumptions.\n')
    commit(repos['workflow'])
    config = {'id': 'demo', 'catalog_source': 'docs', 'sources': {
        alias: {'repository': url, 'ref': 'published' if alias == 'lab' else 'HEAD', 'role': alias}
        for alias, url in urls.items()},
        'include': [{'source': 'lab', 'path': 'results/summary.json', 'kind': 'results'}],
        'max_inline_bytes': 1000000}
    return config, repos, published
