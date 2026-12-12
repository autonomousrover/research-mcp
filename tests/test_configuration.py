from pathlib import Path
import tempfile
import tomllib
import unittest
from research_mcp.configuration import configure


class ConfigurationTests(unittest.TestCase):
    def test_preview_apply_preserve_other_settings_and_idempotence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe, catalog, user = [root / name for name in ('research-mcp', 'research.json', 'config.toml')]
            exe.touch(); catalog.touch()
            user.write_text(f'model = "test"\n[mcp_servers.research-mcp]\ncommand = "{exe}"\nargs = ["serve", "{catalog}", "--transport", "stdio"]\n[mcp_servers.other]\ncommand = "unchanged"\n')
            before = user.read_bytes()
            preview = configure([root], exe, catalog, user)
            self.assertEqual(len(preview['changes']), 2)
            self.assertEqual(user.read_bytes(), before)
            self.assertFalse((root / '.codex/config.toml').exists())
            result = configure([root], exe, catalog, user, True)
            self.assertEqual(Path(result['changes'][-1]['backup']).read_bytes(), before)
            self.assertEqual(tomllib.loads(user.read_text()), {'model': 'test', 'mcp_servers': {'other': {'command': 'unchanged'}}})
            scoped = tomllib.loads((root / '.codex/config.toml').read_text())
            self.assertTrue(scoped['mcp_servers']['research-mcp']['enabled'])
            self.assertEqual(configure([root], exe, catalog, user, True)['changes'], [])

    def test_different_global_target_is_refused_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe, catalog, user = [root / name for name in ('research-mcp', 'research.json', 'config.toml')]
            exe.touch(); catalog.touch()
            user.write_text('[mcp_servers.research-mcp]\ncommand = "someone-else"\nargs = []\n')
            with self.assertRaisesRegex(ValueError, 'target differs'):
                configure([root], exe, catalog, user, True)
            self.assertFalse((root / '.codex').exists())
