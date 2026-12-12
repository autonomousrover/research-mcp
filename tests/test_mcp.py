import json
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

from fixtures import fixture
from research_mcp.catalog import build_catalog, write_catalog
try:
    from mcp import Client, StdioServerParameters
except ImportError:
    Client = None
try:
    from research_mcp.server import create_server
except ImportError:
    create_server = None


@unittest.skipIf(Client is None, 'Install the protocol extra to run real SDK integration tests')
class McpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        import asyncio
        asyncio.get_running_loop().slow_callback_duration = 2
        p, repos, _ = fixture(self.temp.name)
        self.path = Path(self.temp.name) / 'research.json'
        write_catalog(build_catalog(p, repos), self.path)

    async def test_initialize_tools_resource_and_cited_search_over_stdio(self):
        self.assertIsNotNone(create_server, 'MCP adapter is not implemented')
        params = StdioServerParameters(command=sys.executable,
            args=['-m', 'research_mcp', 'serve', str(self.path)],
            env={'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src')})
        async with Client(params, read_timeout_seconds=15) as client:
            tools = await client.list_tools()
            self.assertEqual({t.name for t in tools.tools}, {'search_research', 'fetch_research'})
            self.assertTrue(all(t.annotations.read_only_hint for t in tools.tools))
            found = await client.call_tool('search_research', {'query': 'Pi battery', 'evidence_kind': 'simulation', 'status': 'completed'})
            result = found.structured_content
            self.assertTrue(result['results'])
            ident = result['results'][0]['id']
            full = await client.call_tool('fetch_research', {'id': ident})
            self.assertIn('Simulation', full.structured_content['text'])
            resource = await client.read_resource('research://catalog')
            packet = json.loads(resource.contents[0].text)
            self.assertEqual(packet['payload_sha256'], result['payload_sha256'])

    async def test_unknown_id_is_a_tool_error(self):
        self.assertIsNotNone(create_server, 'MCP adapter is not implemented')
        async with Client(create_server(self.path)) as client:
            result = await client.call_tool('fetch_research', {'id': 'missing'})
            self.assertTrue(result.is_error)

    async def test_concurrent_independent_clients_close_their_owned_servers(self):
        state = Path(self.temp.name) / 'runtime'
        params = StdioServerParameters(command=sys.executable,
            args=['-m', 'research_mcp', 'serve', str(self.path)],
            env={'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src'),
                 'RESEARCH_MCP_STATE_DIR': str(state)})
        ready = asyncio.Event()
        count = 0
        async def session():
            nonlocal count
            async with Client(params, read_timeout_seconds=15) as client:
                count += 1
                if count == 3:
                    ready.set()
                await asyncio.wait_for(ready.wait(), 10)
                self.assertEqual(len(list(state.glob('*.json'))), 3)
                response = await client.call_tool('search_research', {'query': 'Pi battery'})
                self.assertFalse(response.is_error)
                return response.structured_content['payload_sha256']
        results = await asyncio.gather(*(session() for _ in range(3)))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(list(state.glob('*.json')), [])

    async def test_invalid_catalog_is_rejected_at_startup(self):
        self.assertIsNotNone(create_server, 'MCP adapter is not implemented')
        x = json.loads(self.path.read_text())
        x['records'][0]['text'] = 'invented'
        self.path.write_text(json.dumps(x))
        with self.assertRaises(ValueError):
            create_server(self.path, eager=True)
