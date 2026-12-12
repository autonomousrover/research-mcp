"""Best-effort private lifecycle receipts. These are diagnostics, never research evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import __version__
from .snapshot import Snapshot


def state_root():
    return Path(os.environ.get('RESEARCH_MCP_STATE_DIR',
                               str(Path.home() / '.local/state/research-mcp')))


def process_start(pid):
    try:
        result = subprocess.run(['ps', '-p', str(pid), '-o', 'lstart='],
                                capture_output=True, text=True, timeout=3, check=True)
        return ' '.join(result.stdout.split()) or None
    except (OSError, subprocess.SubprocessError):
        return None


class SnapshotContext:
    def __init__(self, path, transport):
        self.receipt = None
        self.data = dict(pid=os.getpid(), parent_pid=os.getppid(),
                         process_start=process_start(os.getpid()), started_at=time.time(),
                         transport=transport, runtime_version=__version__,
                         client_state='connected-or-waiting', loaded=False,
                         payload_sha256=None, file_sha256=None)
        self.snapshot = Snapshot(path, self.update)
        self.data.update(snapshot=str(self.snapshot.path), snapshot_identity=self.snapshot.identity)

    def write(self):
        if self.receipt is None:
            return
        temporary = self.receipt.with_suffix('.tmp')
        try:
            with open(temporary, 'w', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                json.dump(self.data, stream)
            os.replace(temporary, self.receipt)
        except OSError as error:
            print('research-mcp: lifecycle receipt unavailable: ' + str(error), file=sys.stderr)
        finally:
            temporary.unlink(missing_ok=True)

    def update(self, snapshot):
        self.data.update(loaded=snapshot.value is not None, file_sha256=snapshot.file_sha256,
                         payload_sha256=snapshot.payload_sha256,
                         load_error=snapshot.error)
        self.write()

    def __enter__(self):
        try:
            root = state_root()
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.receipt = root / f'{os.getpid()}.json'
            self.write()
        except OSError as error:
            print('research-mcp: lifecycle receipt unavailable: ' + str(error), file=sys.stderr)
        return self.snapshot

    def __exit__(self, *exc):
        # A surviving process in this state has returned from the transport.
        self.data['client_state'] = 'disconnected'
        self.write()
        self.snapshot.close()
        if self.receipt is not None:
            self.receipt.unlink(missing_ok=True)
