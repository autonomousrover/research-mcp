"""Bounded deterministic retrieval; the caller interprets source-backed evidence."""
import copy
import json
import re
import unicodedata
from .catalog import KINDS, STATUSES

STOP = set('a an and are as at be by can could did do does for from how i in is it of on or our that the their this to was we what when which why with would'.split())
ALIASES = [
    {'pi', 'rpi', 'raspberry', 'brain', 'compute'},
    {'battery', 'batteries', 'pack', 'packs'},
    {'shutdown', 'shut', 'off', 'isolation'},
    {'motor', 'motors', 'driving', 'propulsion'},
]


def tokens(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))
    text = re.sub(r'(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])', ' ', text)
    return re.findall(r'[^\W_]+', text)


def _items(value):
    for r in value['records']:
        yield r, 'record', [r['metadata']]
    stages = {r['stage_id']: r['metadata'] for r in value['records']}
    for d in value['documents']:
        yield d, d['kind'], [stages[o] for o in d.get('owners', [])]


def search(value, query, evidence_kind='', status='', limit=10):
    if not isinstance(query, str) or len(query) > 4096:
        raise ValueError('Query must be a string with at most4096characters')
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise ValueError('limit must be between1 and50')
    if evidence_kind and evidence_kind not in KINDS or status and status not in STATUSES:
        raise ValueError('Unknown evidence kind or status')
    terms = sorted(set(tokens(query)) - STOP)
    groups = [next((a for a in ALIASES if term in a), {term}) for term in terms]
    results = []
    if groups:
        for item, kind, metadata in _items(value):
            matching = [m for m in metadata if (not evidence_kind or m['evidence_kind'] == evidence_kind)
                        and (not status or m['status'] == status)]
            if (evidence_kind or status) and not matching:
                continue
            title = set(tokens(item['title']))
            notebook = item.get('text', '')
            narrative = notebook
            metadata_text = ''
            if kind == 'record':
                m = item['metadata']
                metadata_text = '\n'.join(k + ': ' + str(m.get(k, '')) for k in ('question', 'outcome', 'next_steps'))
                narrative = metadata_text + '\n' + notebook
            words = set(tokens(narrative))
            matched = sum(bool(group & (title | words)) for group in groups)
            if not matched:
                continue
            coverage = matched / len(groups)
            score = round(coverage * 10 + sum(bool(g & title) for g in groups) * 3 + (2 if kind == 'record' else 0), 4)
            citation = item['source']
            if kind == 'record' and any(g & set(tokens(metadata_text)) for g in groups):
                narrative = metadata_text
                citation = dict(value['registry_source'], json_pointer=item['registry_pointer'])
            else:
                narrative = notebook
            at = next((m.start() for m in re.finditer(r'\w+', narrative)
                       if set(tokens(m.group())) & set.union(*groups)), 0)
            start = max(0, at - 100)
            excerpt = narrative[start:start + 650]
            entry = dict(id=item['id'], title=item['title'], kind=kind, score=score, excerpt=excerpt,
                         citation=copy.deepcopy(citation), evidence_kind=matching[0]['evidence_kind'] if matching else 'documentation',
                         status=matching[0]['status'] if matching else 'not-applicable')
            if len(matching) > 1:
                entry['evidence_kinds'] = sorted({m['evidence_kind'] for m in matching})
                entry['statuses'] = sorted({m['status'] for m in matching})
            results.append(entry)
    results.sort(key=lambda r: (-r['score'], r['id']))
    return dict(project_id=value['project_id'], payload_sha256=value['payload_sha256'],
                sources=copy.deepcopy(value['sources']), total_matches=len(results), results=results[:limit])


def fetch(value, ident):
    for r in value['records']:
        if r['id'] == ident:
            result = copy.deepcopy(r)
            stage = r['stage_id']
            result['relationships'] = [copy.deepcopy(e) for e in value['edges'] if stage in (e['from'], e['to'])]
            classification = value.get('hierarchy', {}).get('classifications', {}).get(stage, {})
            result['classification'] = copy.deepcopy(classification)
            result['milestones'] = [copy.deepcopy(m) for m in value.get('hierarchy', {}).get('milestones', [])
                                    if m['id'] in classification.get('milestones', [])]
            result['related_documents'] = [dict(id=d['id'], title=d['title'], kind=d['kind'], source=copy.deepcopy(d['source']))
                                           for d in value['documents'] if stage in d.get('owners', [])]
            result['payload_sha256'] = value['payload_sha256']
            return result
    for d in value['documents']:
        if d['id'] == ident:
            return copy.deepcopy(d) | {'payload_sha256': value['payload_sha256']}
    raise ValueError('Unknown research ID: ' + str(ident))
