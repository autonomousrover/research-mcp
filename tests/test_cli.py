import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from fixtures import fixture


class CliTests(unittest.TestCase):
    def test_build_validate_search_fetch_and_freshness_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, repos, _ = fixture(tmp)
            config = Path(tmp) / 'project.json'
            config.write_text(json.dumps(project))
            catalog = Path(tmp) / 'research.json'
            def run(*args):
                return subprocess.run([sys.executable, '-m', 'research_mcp', *map(str, args)],
                                      capture_output=True, text=True, env=os.environ)
            bindings = [arg for alias, path in repos.items() for arg in ('--repo', f'{alias}={path}')]
            result = run('build', '--project', config, *bindings, '--output', catalog)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['records'], 2)
            self.assertEqual(run('validate', catalog).returncode, 0)
            found = run('search', catalog, 'Pi battery', '--status', 'completed')
            ident = json.loads(found.stdout)['results'][0]['id']
            self.assertEqual(run('fetch', catalog, ident).returncode, 0)
            self.assertNotEqual(run('fetch', catalog, 'missing').returncode, 0)
            self.assertTrue(json.loads(run('check', catalog, *bindings).stdout)['fresh'])
            blocked = run('build', '--project', config, *bindings, '--output', repos['lab'] / 'inputs.json')
            self.assertNotEqual(blocked.returncode, 0)
            self.assertEqual(json.loads((repos['lab'] / 'inputs.json').read_text())['battery_wh'], 5.032)
