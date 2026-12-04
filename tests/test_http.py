import asyncio
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest

from fixtures import fixture, put, commit
from research_mcp.catalog import build_catalog, write_catalog

try:
    from mcp import Client
except ImportError:
    Client = None


@unittest.skipUnless(os.environ.get('RESEARCH_MCP_HTTP_TEST') == '1' and Client is not None,
                     'Set RESEARCH_MCP_HTTP_TEST=1 with the protocol extra to bind localhost')
class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_initialize_search_fetch_and_resource_over_streamable_http(self):
        asyncio.get_running_loop().slow_callback_duration = 2
        with tempfile.TemporaryDirectory() as directory:
            project, repos, _ = fixture(directory)
            project['max_inline_bytes'] = 2000000
            notebook = repos['docs'] / 'research/notebooks/pi-test-001.md'
            put(repos['docs'], 'research/notebooks/pi-test-001.md', notebook.read_text() + '\n' + 'x' * 1100000)
            commit(repos['docs'], 'large catalog transport fixture')
            path = Path(directory) / 'research.json'
            catalog = build_catalog(project, repos)
            write_catalog(catalog, path)
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0))
                port = reservation.getsockname()[1]
            environment = os.environ.copy()
            environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
            with tempfile.TemporaryFile(mode='w+b') as log:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, '-m', 'research_mcp', 'serve', str(path),
                    '--transport', 'streamable-http', '--host', '127.0.0.1', '--port', str(port),
                    stdout=log, stderr=log, env=environment)
                try:
                    deadline = asyncio.get_running_loop().time() + 20
                    while True:
                        if process.returncode is not None:
                            log.seek(0)
                            self.fail('HTTP server exited before readiness: ' + log.read().decode(errors='replace'))
                        try:
                            _, writer = await asyncio.wait_for(
                                asyncio.open_connection('127.0.0.1', port), timeout=0.5)
                            writer.close()
                            await writer.wait_closed()
                            break
                        except (OSError, asyncio.TimeoutError):
                            if asyncio.get_running_loop().time() >= deadline:
                                log.seek(0)
                                self.fail('HTTP startup exceeded20seconds: ' + log.read().decode(errors='replace'))
                            await asyncio.sleep(0.1)
                    async with Client(f'http://127.0.0.1:{port}/mcp', mode='auto',
                                      read_timeout_seconds=10) as client:
                        self.assertTrue(client.protocol_version)
                        self.assertEqual(client.server_info.name, 'research-mcp')
                        tools = await client.list_tools()
                        self.assertEqual({tool.name for tool in tools.tools},
                                         {'search_research', 'fetch_research'})
                        self.assertTrue(all(tool.annotations.read_only_hint for tool in tools.tools))
                        response = await client.call_tool('search_research', {
                            'query': 'Pi battery', 'evidence_kind': 'simulation', 'status': 'completed', 'limit': 10})
                        found = response.structured_content
                        self.assertFalse(response.is_error)
                        self.assertTrue(found['results'])
                        self.assertTrue(all(item['status'] == 'completed' and item['evidence_kind'] == 'simulation'
                                            for item in found['results']))
                        full = await client.call_tool('fetch_research', {'id': found['results'][0]['id']})
                        self.assertIn('not measured hardware', full.structured_content['text'])
                        resource = await client.read_resource('research://catalog')
                        packet = json.loads(resource.contents[0].text)
                        self.assertEqual(packet['payload_sha256'], catalog['payload_sha256'])
                        self.assertEqual(found['payload_sha256'], packet['payload_sha256'])
                        self.assertEqual(full.structured_content['payload_sha256'], packet['payload_sha256'])
                        missing = await client.call_tool('fetch_research', {'id': 'missing'})
                        self.assertTrue(missing.is_error)
                finally:
                    if process.returncode is None:
                        process.terminate()
                        try:
                            await asyncio.wait_for(process.wait(), timeout=5)
                        except asyncio.TimeoutError:
                            process.kill()
                            await asyncio.wait_for(process.wait(), timeout=5)
