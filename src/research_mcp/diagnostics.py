"""Conservative macOS/POSIX process inventory; unknown is never safe to kill."""
import json
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess

from .runtime import state_root, process_start


def command(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise ValueError('Diagnostic command failed: ' + ' '.join(args) + ': ' + result.stderr.strip())
    return result.stdout


def parse_processes(raw):
    result = []
    for line in raw.splitlines():
        fields = line.split(None, 9)
        if len(fields) != 10:
            continue
        pid, parent, *rest = fields
        started = ' '.join(rest[:5])
        age, rss, cmd = rest[5:]
        executable = Path(cmd.split()[0]).name.lower()
        if not (executable.startswith('python') or executable == 'research-mcp'):
            continue
        match = re.search(r'(?:research-mcp|research_mcp)\s+serve\s+(.+?)(?=\s+--|$)', cmd)
        if not match or not pid.isdigit():
            continue
        result.append(dict(pid=int(pid), parent_pid=int(parent), process_start=started,
                           age=age, rss_bytes=int(rss) * 1024, command=cmd,
                           snapshot=match[1].strip('"\'')))
    return result


def safe_to_terminate(process, receipt):
    # Parent/age/name/low CPU and a stale timestamp are all insufficient proof.
    return bool(receipt and receipt.get('process_start') == process['process_start']
                and receipt.get('pid') == process['pid'] and receipt.get('transport') == 'stdio'
                and receipt.get('snapshot') == process['snapshot']
                and receipt.get('client_state') == 'disconnected')


def inventory(footprints=False):
    processes = parse_processes(command(['ps', '-axo', 'pid=,ppid=,lstart=,etime=,rss=,command=']))
    disk = {}
    for process in processes:
        path = process['snapshot']
        if path not in disk:
            try:
                digest = hashlib.sha256()
                payload, tail = None, b''
                with open(path, 'rb') as stream:
                    while chunk := stream.read(1024 * 1024):
                        digest.update(chunk)
                        match = re.search(rb'\n  "payload_sha256": "([a-f0-9]{64})"', tail + chunk)
                        if match:
                            payload = match[1].decode()
                        tail = chunk[-128:]
                disk[path] = dict(file_sha256=digest.hexdigest(), declared_payload_sha256=payload,
                                  note='Current disk bytes; not validation or proof of a legacy process snapshot')
            except OSError as error:
                disk[path] = dict(error=str(error))
        process['on_disk_snapshot'] = disk[path]
        try:
            receipt = json.loads((state_root() / f'{process["pid"]}.json').read_text())
            if receipt.get('process_start') != process['process_start']:
                receipt = None
        except (OSError, ValueError):
            receipt = None
        process['runtime'] = receipt
        process['loaded_payload_sha256'] = receipt.get('payload_sha256') if receipt else None
        process['loaded_file_sha256'] = receipt.get('file_sha256') if receipt else None
        process['safe_to_terminate'] = safe_to_terminate(process, receipt)
        process['termination_reason'] = ('transport has returned; matching lifecycle receipt' if process['safe_to_terminate']
                                         else 'no verified disconnect; preserve this client')
        try:
            pipes = command(['lsof', '-nP', '-a', '-p', str(process['pid']), '-d', '0-32'])
            parent = command(['lsof', '-nP', '-p', str(process['parent_pid'])])
            targets = re.findall(r'PIPE.*?->(0x[0-9a-f]+)', pipes)
            peers = [p for p in targets if re.search(r'\s' + re.escape(p) + r'\s', parent)]
            process['client_connection'] = 'parent-holds-pipe-peers' if peers else 'unknown'
            process['parent_pipe_peers'] = peers
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            process['client_connection'] = 'unknown'
            process['connection_error'] = str(error)
        if receipt and receipt.get('client_state') == 'disconnected':
            process['client_connection'] = 'disconnected'
        if footprints:
            try:
                output = command(['footprint', '-p', str(process['pid'])])
                process['memory_footprint'] = [s.strip() for s in output.splitlines() if 'phys_footprint' in s]
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                process['memory_footprint'] = None
                process['footprint_error'] = str(error)
    return dict(instances=processes, note='RSS excludes compressed memory; use --footprint on macOS. '
                'Legacy loaded hashes are unknown; disk contents do not prove the loaded snapshot.')


def cleanup(pid=None, expected_start=None):
    if pid is None:
        # Remove dead receipts only. os.kill(pid, 0) failure other than ESRCH is unknown.
        removed = []
        for path in state_root().glob('*.json'):
            if not path.stem.isdigit():
                continue
            try:
                os.kill(int(path.stem), 0)
            except ProcessLookupError:
                path.unlink()
                removed.append(str(path))
            except PermissionError:
                continue
        return dict(removed_dead_receipts=removed, signalled=[])
    if not expected_start:
        raise ValueError('--expect-start from diagnostics is required for process cleanup')
    for process in inventory()['instances']:
        if process['pid'] == pid:
            if process['process_start'] != expected_start or not process['safe_to_terminate']:
                raise ValueError('Refusing termination: process identity or verified disconnect is missing')
            # Recheck identity and receipt immediately before signalling; never SIGKILL/escalate.
            receipt = json.loads((state_root() / f'{pid}.json').read_text())
            if process_start(pid) != expected_start or not safe_to_terminate(process, receipt):
                raise ValueError('Process state changed; refusing termination')
            os.kill(pid, signal.SIGTERM)
            return dict(signalled=[pid])
    raise ValueError('No matching research-mcp instance')
