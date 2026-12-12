import concurrent.futures
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tempfile
import unittest
from unittest.mock import patch

from fixtures import fixture
from research_mcp.catalog import build_catalog, write_catalog, digest, encoded
from research_mcp.snapshot import Snapshot
from research_mcp.diagnostics import parse_processes, safe_to_terminate, cleanup


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        project, repos, _ = fixture(self.temp.name)
        self.value = build_catalog(project, repos)
        self.path = Path(self.temp.name) / 'research.json'
        write_catalog(self.value, self.path)

    def test_streamed_digest_is_byte_compatible_including_unicode_and_nested_data(self):
        value = copy.deepcopy(self.value)
        value['extra'] = ['é🚗', {'a': [1, 2.5, None, False], 'z': '\n'}]
        self.assertEqual(digest(value), hashlib.sha256(encoded({k: v for k, v in value.items()
                                                              if k != 'payload_sha256'})).hexdigest())

    def test_lazy_snapshot_pins_inode_across_repeated_atomic_rebuilds(self):
        pinned = Snapshot(self.path)
        self.addCleanup(pinned.close)
        self.assertIsNone(pinned.value)
        for index in range(3):
            updated = copy.deepcopy(self.value)
            updated['project_id'] = f'new-{index}'
            write_catalog(updated, self.path)
        self.assertEqual(pinned.get()['project_id'], self.value['project_id'])
        fresh = Snapshot(self.path)
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.get()['project_id'], 'new-2')
        self.assertNotEqual(fresh.get()['payload_sha256'], pinned.get()['payload_sha256'])

    def test_concurrent_first_calls_validate_only_once(self):
        from research_mcp.catalog import validate_catalog
        snapshot = Snapshot(self.path)
        self.addCleanup(snapshot.close)
        with patch('research_mcp.snapshot.validate_catalog', wraps=validate_catalog) as validate:
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                values = list(pool.map(lambda _: snapshot.get(), range(8)))
        self.assertEqual(validate.call_count, 1)
        self.assertTrue(all(v is values[0] for v in values))
        snapshot.close()
        self.assertIsNone(snapshot.value)
        self.assertTrue(snapshot._stream.closed)

    def test_idle_eviction_and_reload_keep_the_original_pinned_snapshot(self):
        snapshot = Snapshot(self.path)
        self.addCleanup(snapshot.close)
        original_hash = snapshot.get()['payload_sha256']
        self.assertFalse(snapshot.unload_if_idle(300))
        snapshot.last_used -= 301
        self.assertTrue(snapshot.unload_if_idle(300))
        self.assertIsNone(snapshot.value)
        self.assertEqual(snapshot.payload_sha256, original_hash)
        updated = copy.deepcopy(self.value)
        updated['project_id'] = 'new-version'
        write_catalog(updated, self.path)
        self.assertEqual(snapshot.get()['payload_sha256'], original_hash)

    def test_failed_load_is_not_retried_and_releases_file(self):
        self.path.write_text('{"not": "a catalog"}')
        snapshot = Snapshot(self.path)
        self.addCleanup(snapshot.close)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, 'Invalid research snapshot'):
                snapshot.get()
        self.assertIsNone(snapshot.value)
        self.assertTrue(snapshot._stream.closed)

    def test_full_fetch_and_resource_contract_is_preserved(self):
        from research_mcp.search import fetch
        snapshot = Snapshot(self.path)
        self.addCleanup(snapshot.close)
        value = snapshot.get()
        for document in self.value['documents']:
            self.assertEqual(fetch(value, document['id']), fetch(self.value, document['id']))
        self.assertEqual(json.loads(snapshot.resource()), self.value)
        self.assertEqual(snapshot.file_sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_in_place_changes_rejected_both_before_and_after_first_load(self):
        snapshot = Snapshot(self.path)
        self.addCleanup(snapshot.close)
        snapshot.get()
        self.path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'modified in place'):
            snapshot.resource()
        snapshot2 = Snapshot(self.path)
        self.addCleanup(snapshot2.close)
        self.path.write_text('{"changed": true}')
        with self.assertRaisesRegex(ValueError, 'modified in place'):
            snapshot2.get()


class DiagnosticsTests(unittest.TestCase):
    def test_live_parent_and_age_do_not_authorize_cleanup(self):
        raw = ('1106 740 Sat Dec 12 09:31:31 2026 02:26:12 3904 /venv/bin/python /venv/bin/research-mcp serve /path with spaces/research.json --transport stdio\n'
               '2000 1 Sat Dec 12 09:31:31 2026 99:00 3904 /bin/zsh -c echo research-mcp serve fake\n')
        parsed = parse_processes(raw)
        self.assertEqual(len(parsed), 1)
        process = parsed[0]
        self.assertEqual(process['snapshot'], '/path with spaces/research.json')
        self.assertFalse(safe_to_terminate(process, None))
        receipt = dict(pid=1106, process_start=process['process_start'], transport='stdio',
                       snapshot=process['snapshot'], client_state='connected-or-waiting')
        self.assertFalse(safe_to_terminate(process, receipt))
        receipt['client_state'] = 'disconnected'
        self.assertTrue(safe_to_terminate(process, receipt))
        receipt['process_start'] = 'reused-pid'
        self.assertFalse(safe_to_terminate(process, receipt))

    def test_cleanup_refuses_unknown_connection_and_requires_identity(self):
        with self.assertRaisesRegex(ValueError, 'expect-start'):
            cleanup(123)
        with patch('research_mcp.diagnostics.inventory', return_value={'instances': [
                dict(pid=123, process_start='token', safe_to_terminate=False)]}), \
                patch('research_mcp.diagnostics.os.kill') as kill:
            with self.assertRaisesRegex(ValueError, 'Refusing'):
                cleanup(123, 'token')
            kill.assert_not_called()


try:
    import mcp
except ImportError:
    mcp = None


@unittest.skipIf(mcp is None, 'Protocol extra required')
class ProcessTests(unittest.TestCase):
    def test_client_process_crash_closes_wire_and_server_exits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'unused.json'
            path.write_text('{}')
            state = Path(directory) / 'state'
            env = dict(os.environ, RESEARCH_MCP_STATE_DIR=str(state))
            script = '''import asyncio, sys, os
from mcp import Client, StdioServerParameters
async def main():
    params = StdioServerParameters(command=sys.executable, args=['-m', 'research_mcp', 'serve', sys.argv[1]], env=dict(os.environ))
    async with Client(params):
        await asyncio.sleep(60)
asyncio.run(main())
'''
            client = subprocess.Popen([sys.executable, '-c', script, str(path)], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            server_pid = None
            try:
                deadline = time.monotonic() + 10
                while not list(state.glob('*.json')):
                    if time.monotonic() > deadline:
                        self.fail('Client never initialized its owned server')
                    time.sleep(.05)
                receipt = next(state.glob('*.json'))
                server_pid = json.loads(receipt.read_text())['pid']
                client.terminate()
                client.wait(timeout=5)
                deadline = time.monotonic() + 10
                while receipt.exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertFalse(receipt.exists(), 'Server failed to release its receipt after client pipe closure')
            finally:
                if client.poll() is None:
                    client.kill()
                    client.wait()
                if server_pid is not None and list(state.glob('*.json')):
                    try:
                        os.kill(server_pid, 15)
                    except ProcessLookupError:
                        pass

    def test_eof_without_research_call_and_failed_eager_start_leave_no_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'invalid.json'
            path.write_text('{}')
            env = dict(os.environ, RESEARCH_MCP_STATE_DIR=str(Path(directory) / 'state'))
            for options, expected in [([], 0), (['--eager'], 1)]:
                child = subprocess.Popen([sys.executable, '-m', 'research_mcp', 'serve', str(path), *options],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                try:
                    stdout, stderr = child.communicate(timeout=10)
                    self.assertEqual(child.returncode, expected, stderr.decode())
                    self.assertEqual(list((Path(directory) / 'state').glob('*.json')), [])
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
