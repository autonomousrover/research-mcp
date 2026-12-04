import copy
import tempfile
import unittest
from fixtures import fixture
from research_mcp.catalog import build_catalog
try:
    from research_mcp.search import search, fetch
except ImportError:
    search = fetch = None


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        p, repos, _ = fixture(self.temp.name)
        self.catalog = build_catalog(p, repos)

    def run_search(self, query, **kwargs):
        self.assertIsNotNone(search, 'Research search is not implemented')
        return search(self.catalog, query, **kwargs)

    def test_natural_question_returns_cited_records_with_scope(self):
        x = self.run_search('Why can the brain battery not boot the raspberry pi?', evidence_kind='simulation', status='completed')
        self.assertTrue(x['results'])
        r = x['results'][0]
        self.assertEqual(r['id'], 'demo:stage:pi-test-001')
        self.assertEqual(r['evidence_kind'], 'simulation')
        self.assertIn('/blob/', r['citation']['url'])
        self.assertEqual(len(r['citation']['commit']), 40)
        self.assertEqual(len(r['citation']['sha256']), 64)
        self.assertLessEqual(len(r['excerpt']), 700)
        self.assertIn('payload_sha256', x)

    def test_unrelated_or_empty_query_does_not_invent_a_match(self):
        self.assertEqual(self.run_search('amegazorp extraterrestrialcake')['results'], [])
        self.assertEqual(self.run_search('')['results'], [])

    def test_superseded_evidence_is_retained_and_filterable(self):
        x = self.run_search('Pi policy', status='superseded')
        self.assertTrue(x['results'])
        self.assertTrue(all(r['status'] == 'superseded' for r in x['results']))

    def test_fetch_exposes_results_graph_and_pending_acceptance(self):
        self.assertIsNotNone(fetch, 'Fetch is not implemented')
        x = fetch(self.catalog, 'demo:stage:pi-test-001')
        self.assertIn('not measured hardware', x['text'])
        self.assertEqual(x['relationships'][0]['relation'], 'superseded_by')
        self.assertEqual(x['milestones'][0]['acceptance'][0]['verdict'], 'pending')
        self.assertTrue(x['related_documents'])
        d = next(d for d in self.catalog['documents'] if d['kind'] == 'results')
        self.assertEqual(fetch(self.catalog, d['id'])['data']['high_sleep']['distance_m'], 0)

    def test_unknown_id_and_bad_filters_fail_clearly(self):
        self.assertIsNotNone(fetch, 'Fetch missing')
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            fetch(self.catalog, 'missing')
        with self.assertRaises(ValueError):
            self.run_search('Pi', limit=1000)
        with self.assertRaises(ValueError):
            self.run_search('Pi', evidence_kind='proven-real-rover')

    def test_search_and_fetch_do_not_mutate_catalog(self):
        self.assertIsNotNone(fetch, 'Fetch missing')
        before = copy.deepcopy(self.catalog)
        x = fetch(self.catalog, 'demo:stage:pi-test-001')
        x['metadata']['outcome'] = 'changed by client'
        result = self.run_search('Pi battery')
        result['sources']['docs']['commit'] = '0' * 40
        result['results'][0]['citation']['url'] = 'https://example.invalid/changed'
        self.assertEqual(self.catalog, before)


class NumericSearchTests(unittest.TestCase):
    setUp = SearchTests.setUp
    run_search = SearchTests.run_search

    def test_numeric_capacity_is_found_inside_pack_notation(self):
        x = copy.deepcopy(self.catalog)
        x['records'][0]['title'] += ' 850mAh'
        r = self.run_search('850')
        self.assertEqual(r['results'], [])
        self.assertIsNotNone(search)
        self.assertTrue(search(x, '850')['results'])


class MetadataCitationTests(unittest.TestCase):
    setUp = SearchTests.setUp
    run_search = SearchTests.run_search

    def test_metadata_only_excerpt_cites_registry_bytes(self):
        r = self.run_search('protected wake allowance', limit=1)['results'][0]
        self.assertIn('protected wake allowance', r['excerpt'])
        self.assertEqual(r['citation']['path'], 'research/registry.json')
