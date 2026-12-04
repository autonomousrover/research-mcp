import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fixtures import fixture, put, commit, git
try:
    from research_mcp.catalog import build_catalog, write_catalog, load_catalog, check_sources
except ImportError:
    build_catalog = write_catalog = load_catalog = check_sources = None


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config, self.repos, self.published = fixture(self.temp.name)

    def build(self):
        self.assertIsNotNone(build_catalog, 'Single JSON catalog exporter is not implemented')
        return build_catalog(self.config, self.repos)

    def test_consolidated_catalog_preserves_evidence_and_historical_snapshot(self):
        put(self.repos['lab'], 'inputs.json', {'battery_wh': 99})
        commit(self.repos['lab'], 'new unpublished inputs')
        x = self.build()
        self.assertEqual(len(x['records']), 2)
        self.assertEqual(x['sources']['lab']['commit'], self.published)
        item = next(n for n in x['records'] if n['stage_id'] == 'pi-test-001')
        self.assertIn('not measured hardware', item['text'])
        self.assertEqual(item['metadata']['evidence_kind'], 'simulation')
        self.assertEqual(item['metadata']['artifacts'][0]['verification'], 'verified')
        self.assertEqual(x['hierarchy']['milestones'][0]['acceptance'][0]['verdict'], 'pending')
        self.assertTrue(any(d['kind'] == 'results' and d['data']['high_sleep']['distance_m'] == 0 for d in x['documents']))
        self.assertTrue(any('Preserve failed' in d['text'] for d in x['documents']))

    def test_repeat_builds_are_byte_identical_and_loadable_without_repositories(self):
        a = self.build()
        p = Path(self.temp.name) / 'research.json'
        write_catalog(a, p)
        first = p.read_bytes()
        write_catalog(self.build(), p)
        self.assertEqual(first, p.read_bytes())
        self.assertEqual(load_catalog(p), a)

    def test_tamper_and_resealed_dangling_edges_are_rejected(self):
        x = self.build()
        p = Path(self.temp.name) / 'research.json'
        write_catalog(x, p)
        altered = json.loads(p.read_text())
        altered['records'][0]['text'] = 'invented bench acceptance'
        p.write_text(json.dumps(altered))
        with self.assertRaisesRegex(ValueError, 'digest'):
            load_catalog(p)
        x['edges'][0]['to'] = 'missing-stage'
        with self.assertRaisesRegex(ValueError, 'edge'):
            write_catalog(x, p)

    def test_failed_validation_leaves_previous_file_untouched(self):
        x = self.build()
        p = Path(self.temp.name) / 'research.json'
        write_catalog(x, p)
        first = p.read_bytes()
        x['records'].append(copy.deepcopy(x['records'][0]))
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            write_catalog(x, p)
        self.assertEqual(first, p.read_bytes())

    def test_repository_identity_and_path_escape_are_rejected(self):
        bad = copy.deepcopy(self.config)
        bad['sources']['lab']['repository'] = 'https://github.com/other/private'
        self.assertIsNotNone(build_catalog, 'Exporter missing')
        with self.assertRaisesRegex(ValueError, 'identity|repository'):
            build_catalog(bad, self.repos)
        bad = copy.deepcopy(self.config)
        bad['include'] = [{'source': 'lab', 'path': '../secret', 'kind': 'results'}]
        with self.assertRaisesRegex(ValueError, 'path'):
            build_catalog(bad, self.repos)

    def test_freshness_and_dirty_source_diagnostics(self):
        x = self.build()
        self.assertTrue(check_sources(x, self.repos)['fresh'])
        put(self.repos['docs'], 'README.md', 'uncommitted change')
        status = check_sources(x, self.repos)
        self.assertFalse(status['fresh'])
        commit(self.repos['docs'], 'new documentation')
        status = check_sources(x, self.repos)
        self.assertFalse(status['fresh'])
        self.assertTrue(any('commit' in reason for reason in status['issues']))

    def test_wrong_artifact_hash_fails_export(self):
        path = self.repos['docs'] / 'research/registry.json'
        r = json.loads(path.read_text())
        r['nodes'][0]['artifacts'][0]['sha256'] = '0' * 64
        put(self.repos['docs'], 'research/registry.json', r)
        commit(self.repos['docs'])
        with self.assertRaisesRegex(ValueError, 'hash'):
            self.build()


if __name__ == '__main__':
    unittest.main()


class AdditionalIntegrityTests(unittest.TestCase):
    setUp = CatalogTests.setUp
    build = CatalogTests.build

    def test_resealed_inline_data_cannot_disagree_with_cited_text(self):
        x = self.build()
        doc = next(d for d in x['documents'] if d['kind'] == 'results')
        doc['data']['high_sleep']['distance_m'] = 123456
        with self.assertRaisesRegex(ValueError, 'data|text|hash'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')

    def test_resealed_text_cannot_keep_an_old_source_hash(self):
        x = self.build()
        x['records'][0]['text'] = 'Field tested and accepted.'
        with self.assertRaisesRegex(ValueError, 'hash'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')

    def test_published_import_must_be_an_immutable_full_commit(self):
        docs = self.repos['docs']
        path = docs / 'research/lab-import.json'
        packet = json.loads(path.read_text())
        packet['commit'] = 'HEAD'
        put(docs, 'research/lab-import.json', packet)
        commit(docs)
        with self.assertRaisesRegex(ValueError, 'commit'):
            self.build()


class ProvenanceRegressionTests(unittest.TestCase):
    setUp = CatalogTests.setUp
    build = CatalogTests.build

    def test_git_replacement_refs_cannot_change_cited_commit_contents(self):
        docs = self.repos['docs']
        original = git(docs, 'rev-parse', 'HEAD')
        put(docs, 'research/notebooks/pi-test-001.md', 'Replacement falsely claims field acceptance.\n')
        replacement = commit(docs)
        git(docs, 'replace', original, replacement)
        self.config['sources']['docs']['ref'] = original
        x = self.build()
        record = next(r for r in x['records'] if r['stage_id'] == 'pi-test-001')
        self.assertIn('not measured hardware', record['text'])
        self.assertEqual(record['source']['commit'], original)

    def test_binary_and_raw_artifacts_keep_hashes_without_embedding_traces(self):
        lab = self.repos['lab']
        put(lab, 'results/raw-steps.csv', 'seconds,watts\n0,2\n1,3\n')
        p = lab / 'figures/image.png'
        p.parent.mkdir()
        p.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        put(lab, 'research/source-map.json', {'schema_version': 1, 'sources': {
            'notes/battery.md': ['pi-test-001'], 'figures/image.png': ['pi-test-001']}})
        current = commit(lab)
        docs = self.repos['docs']
        imported = json.loads((docs / 'research/lab-import.json').read_text())
        imported['commit'] = current
        put(docs, 'research/lab-import.json', imported)
        registry = json.loads((docs / 'research/registry.json').read_text())
        raw = lab / 'results/raw-steps.csv'
        registry['nodes'][0]['artifacts'].append({'repository': self.config['sources']['lab']['repository'],
             'commit': current, 'path': 'results/raw-steps.csv', 'sha256': hashlib.sha256(raw.read_bytes()).hexdigest()})
        put(docs, 'research/registry.json', registry)
        commit(docs)
        x = self.build()
        self.assertFalse(any(d['source']['path'] == 'results/raw-steps.csv' for d in x['documents']))
        ext = {r['path']: r for r in x['external']}
        for name in ['results/raw-steps.csv', 'figures/image.png']:
            self.assertEqual(ext[name]['sha256'], hashlib.sha256((lab / name).read_bytes()).hexdigest())

    def test_hierarchy_rejects_missing_parent_evidence_and_cycles(self):
        x = self.build()
        x['hierarchy']['milestones'][0]['parent'] = 'missing'
        with self.assertRaisesRegex(ValueError, 'parent'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')
        x = self.build()
        x['hierarchy']['milestones'][0]['acceptance'][0]['evidence'] = ['missing-stage']
        with self.assertRaisesRegex(ValueError, 'evidence'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')
        x = self.build()
        x['hierarchy']['milestones'][0]['parent'] = 'power'
        with self.assertRaisesRegex(ValueError, 'cycle'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')


class RegistryConsistencyTests(unittest.TestCase):
    setUp = CatalogTests.setUp
    build = CatalogTests.build

    def test_missing_registry_or_invalid_pointer_fails_before_search(self):
        x = self.build()
        del x['registry_source']
        with self.assertRaisesRegex(ValueError, 'registry'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')
        x = self.build()
        x['records'][0]['registry_pointer'] = '/nodes/999999'
        with self.assertRaisesRegex(ValueError, 'registry'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')

    def test_changed_metadata_cannot_still_cite_original_registry(self):
        x = self.build()
        x['records'][0]['metadata']['outcome'] = 'Invented field acceptance'
        with self.assertRaisesRegex(ValueError, 'registry'):
            write_catalog(x, Path(self.temp.name) / 'bad.json')

    def test_omission_then_inlining_cannot_hide_a_bad_expected_hash(self):
        lab, docs = self.repos['lab'], self.repos['docs']
        put(lab, 'results/raw.csv', 'time,watts\n0,1\n')
        put(lab, 'research/source-map.json', {'schema_version': 1,
            'sources': {'results/raw.csv': ['pi-test-001']}})
        current = commit(lab)
        imp = json.loads((docs / 'research/lab-import.json').read_text())
        imp['commit'] = current
        put(docs, 'research/lab-import.json', imp)
        registry = json.loads((docs / 'research/registry.json').read_text())
        registry['nodes'][0]['artifacts'].append({
            'repository': self.config['sources']['lab']['repository'], 'commit': current,
            'path': 'results/raw.csv', 'sha256': '0' * 64})
        put(docs, 'research/registry.json', registry)
        commit(docs)
        with self.assertRaisesRegex(ValueError, 'hash'):
            self.build()
