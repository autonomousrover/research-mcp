import copy
from importlib.resources import files
import json
import tempfile
import unittest

from fixtures import fixture
from research_mcp.catalog import build_catalog

try:
    from jsonschema import Draft202012Validator, ValidationError
except ImportError:
    Draft202012Validator = None


@unittest.skipIf(Draft202012Validator is None, 'Install the dev extra to check JSON Schema examples')
class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        project, repos, _ = fixture(self.temp.name)
        self.catalog = build_catalog(project, repos)
        resource = files('research_mcp').joinpath('catalog.schema.json')
        self.assertTrue(resource.is_file(), 'Catalog schema must ship as package data')
        self.schema = json.loads(resource.read_text())
        Draft202012Validator.check_schema(self.schema)
        self.validator = Draft202012Validator(self.schema)

    def test_generated_catalog_matches_packaged_schema(self):
        self.validator.validate(self.catalog)

    def test_external_evidence_retains_expected_hash(self):
        external = self.catalog['records'][0]['source'] | {
            'reason': 'not-selected-for-inline', 'bytes': 123, 'verification': 'referenced-not-read'}
        self.catalog['external'].append(external)
        self.validator.validate(self.catalog)
        for field in ('sha256', 'verification'):
            with self.subTest(missing=field):
                broken = copy.deepcopy(self.catalog)
                del broken['external'][-1][field]
                with self.assertRaises(ValidationError):
                    self.validator.validate(broken)

    def test_required_provenance_and_record_fields_are_enforced(self):
        for field in ('sources', 'records', 'documents', 'edges', 'hierarchy', 'project', 'payload_sha256'):
            with self.subTest(missing=field):
                broken = copy.deepcopy(self.catalog)
                del broken[field]
                with self.assertRaises(ValidationError):
                    self.validator.validate(broken)
        for mutate in (
            lambda x: x['records'][0].pop('source'),
            lambda x: x['records'][0]['metadata'].update(evidence_kind='proven'),
            lambda x: x['sources']['docs'].update(commit='main'),
            lambda x: x.update(payload_sha256='bad'),
            lambda x: x['records'][0].update(registry_pointer='missing-node'),
        ):
            with self.subTest(malformed=mutate):
                broken = copy.deepcopy(self.catalog)
                mutate(broken)
                with self.assertRaises(ValidationError):
                    self.validator.validate(broken)
