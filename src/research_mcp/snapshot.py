"""One lazy, pinned snapshot per client; no daemon, cache database or reload thread."""
import hashlib
import gc
import os
import time
from pathlib import Path
from threading import RLock

from .catalog import parse, validate_catalog


class Snapshot:
    def __init__(self, path, on_change=None):
        self.path = Path(path).resolve()
        self._lock = RLock()
        self._stream = self.path.open('rb')
        info = os.fstat(self._stream.fileno())
        self.identity = dict(device=info.st_dev, inode=info.st_ino, bytes=info.st_size,
                             mtime_ns=info.st_mtime_ns)
        self.value = None
        self.file_sha256 = None
        self.payload_sha256 = None
        self.last_used = time.monotonic()
        self.error = None
        self.closed = False
        self.on_change = on_change or (lambda _: None)

    def get(self):
        with self._lock:
            if self.closed:
                raise ValueError('Snapshot is closed')
            if self.error is not None:
                raise ValueError(self.error)
            self.last_used = time.monotonic()
            if self.value is None:
                try:
                    # Opening at startup pins the old inode across atomic catalog promotion.
                    # Writers must use atomic replacement, never modify a served file in place.
                    self._stream.seek(0)
                    raw = self._stream.read()
                    current = os.fstat(self._stream.fileno())
                    if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (
                            self.identity['device'], self.identity['inode'], self.identity['bytes'], self.identity['mtime_ns']):
                        raise ValueError('Served catalog was modified in place; use atomic replacement')
                    self.file_sha256 = hashlib.sha256(raw).hexdigest()
                    candidate = parse(raw)
                    del raw
                    self.value = validate_catalog(candidate)
                    self.payload_sha256 = self.value['payload_sha256']
                except (ValueError, OSError, KeyError, TypeError) as error:
                    self.error = 'Invalid research snapshot: ' + str(error)
                    self._stream.close()
                    raise ValueError(self.error) from error
                finally:
                    self.on_change(self)
            return self.value

    def unload_if_idle(self, seconds):
        with self._lock:
            if self.closed or self.value is None or time.monotonic() - self.last_used < seconds:
                return False
            self.value = None
            # Release Python containers; the OS may reclaim/compress allocator pages later.
            gc.collect()
            self.on_change(self)
            return True

    def resource(self):
        with self._lock:
            self.get()
            self._stream.seek(0)
            raw = self._stream.read()
            if hashlib.sha256(raw).hexdigest() != self.file_sha256:
                raise ValueError('Served catalog was modified in place; use atomic replacement')
            return raw.decode('utf-8')

    def close(self):
        with self._lock:
            self._stream.close()
            self.value = None
            self.closed = True
