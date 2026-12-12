"""Bounded raw stdio probe; owns and always reaps the one server it starts."""
import argparse
import json
import os
from pathlib import Path
import selectors
import subprocess
import time


def measure(pid):
    result = subprocess.run(['footprint', '-p', str(pid)], capture_output=True, text=True, timeout=10)
    return '\n'.join(line.strip() for line in result.stdout.splitlines()
                     if 'Footprint:' in line or 'phys_footprint' in line)


def probe(command):
    with open(os.devnull, 'w') as log:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                 text=True, bufsize=1)
        selector = selectors.DefaultSelector()
        selector.register(child.stdout, selectors.EVENT_READ)
        result = {'command': command, 'pid': child.pid}
        def rpc(ident, method, params):
            child.stdin.write(json.dumps(dict(jsonrpc='2.0', id=ident, method=method, params=params)) + '\n')
            child.stdin.flush()
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if not selector.select(max(0, deadline - time.monotonic())):
                    raise TimeoutError(method)
                line = child.stdout.readline()
                if not line:
                    raise RuntimeError('server exited during ' + method)
                packet = json.loads(line)
                if packet.get('id') == ident:
                    if 'error' in packet:
                        raise RuntimeError(packet['error'])
                    return packet['result']
            raise TimeoutError(method)
        try:
            started = time.monotonic()
            rpc(1, 'initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                 'clientInfo': {'name': 'lifecycle-probe', 'version': '1'}})
            child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            child.stdin.flush()
            rpc(2, 'tools/list', {})
            result['initialize_seconds'] = round(time.monotonic() - started, 3)
            result['idle_memory'] = measure(child.pid)
            time.sleep(5)
            result['idle_memory_after_5s'] = measure(child.pid)
            started = time.monotonic()
            found = rpc(3, 'tools/call', {'name': 'search_research', 'arguments': {
                'query': 'Pi battery', 'evidence_kind': 'simulation', 'status': 'completed', 'limit': 3}})
            if found.get('isError'):
                raise RuntimeError(found)
            data = found['structuredContent']
            result['search_seconds'] = round(time.monotonic() - started, 3)
            result['payload_sha256'] = data['payload_sha256']
            result['sources'] = data['sources']
            result['ids'] = [x['id'] for x in data['results']]
            result['loaded_memory'] = measure(child.pid)
            time.sleep(5)
            result['loaded_memory_after_5s'] = measure(child.pid)
            receipt = Path.home() / '.local/state/research-mcp' / f'{child.pid}.json'
            if receipt.is_file():
                result['runtime_after_loaded_idle'] = json.loads(receipt.read_text())
            full = rpc(4, 'tools/call', {'name': 'fetch_research', 'arguments': {'id': result['ids'][0]}})
            assert full['structuredContent']['payload_sha256'] == data['payload_sha256']
            negative = rpc(5, 'tools/call', {'name': 'search_research', 'arguments': {'query': 'zzzxnonexistent941731'}})
            assert negative['structuredContent']['results'] == []
            result['fetch_and_negative'] = 'passed'
            child.stdin.close()
            try:
                result['eof_exit_code'] = child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                result['eof_exit_code'] = 'timeout'
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            selector.close()
            child.stdout.close()
            if not child.stdin.closed:
                child.stdin.close()
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    output = probe(command)
    args.output.write_text(json.dumps(output, indent=2) + '\n')
    print(json.dumps(output, indent=2))
