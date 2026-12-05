"""Explicit Git snapshot reads. Working-tree contents never supply evidence."""
from collections.abc import Mapping
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.parse import quote


def safe_path(value):
    if not isinstance(value, str) or not value or any(c in value for c in ('\\', '\n', '\r', '\0')):
        raise ValueError('Invalid repository path')
    p = PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or '.git' in p.parts or p.as_posix() != value:
        raise ValueError('Unsafe repository path: ' + value)
    return value


def normalize_url(url):
    if not isinstance(url, str):
        raise ValueError('Repository identity must be a URL')
    if url.startswith('git@github.com:'):
        url = 'https://github.com/' + url.split(':', 1)[1]
    if not url.startswith('https://') or any(c in url for c in ('\n', '\r', '?', '#')):
        raise ValueError('Repository identity requires a canonical HTTPS URL')
    return url.rstrip('/').removesuffix('.git')


def source(repository, commit, path, body=None):
    safe_path(path)
    if not re.fullmatch(r'[a-f0-9]{40}', commit):
        raise ValueError('Source commit must be a full Git SHA')
    result = dict(repository=normalize_url(repository), commit=commit, path=path,
                  url=normalize_url(repository) + '/blob/' + commit + '/' + quote(path))
    if body is not None:
        result['sha256'] = hashlib.sha256(body).hexdigest()
    return result


class _GitTree(Mapping):
    """Listing paths needs only tree entries. Indexing one retains the size tuple."""
    def __init__(self, entries, size):
        self.entries = entries
        self._size = size

    def __iter__(self):
        return iter(self.entries)

    def __len__(self):
        return len(self.entries)

    def __contains__(self, path):
        return path in self.entries

    def __getitem__(self, path):
        mode, oid = self.entries[path]
        return mode, oid, self._size(oid)


class GitReader:
    def __init__(self, root, repository):
        self.root = Path(root).resolve()
        self.repository = normalize_url(repository)
        actual = self.git('remote', 'get-url', 'origin').decode().strip()
        if normalize_url(actual) != self.repository:
            raise ValueError('Repository identity mismatch: ' + self.repository)
        self._trees = {}
        self._commits = {}
        self._sizes = {}
        self._metadata = None
        self._process = self._batch('--batch')

    def _batch(self, option):
        return subprocess.Popen(['git', '--no-replace-objects', '-C', str(self.root), 'cat-file', option],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def git(self, *args):
        try:
            return subprocess.check_output(['git', '--no-replace-objects', '-C', str(self.root), *args], stderr=subprocess.PIPE)
        except (OSError, subprocess.CalledProcessError) as e:
            raise ValueError('Git snapshot operation failed: ' + ' '.join(args[:2])) from e

    def resolve(self, ref):
        if ref not in self._commits:
            value = self.git('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()
            if not re.fullmatch(r'[a-f0-9]{40}', value):
                raise ValueError('Invalid resolved commit')
            self._commits[ref] = value
        return self._commits[ref]

    def tree(self, commit):
        commit = self.resolve(commit)
        if commit not in self._trees:
            items = {}
            for row in self.git('ls-tree', '-rz', commit).split(b'\0'):
                if not row:
                    continue
                head, path = row.split(b'\t', 1)
                mode, kind, oid = head.split()
                if kind == b'blob':
                    items[path.decode()] = (mode.decode(), oid.decode())
            self._trees[commit] = _GitTree(items, self._size)
        return self._trees[commit]

    def _entry(self, path, commit):
        safe_path(path)
        try:
            info = self.tree(commit).entries[path]
        except KeyError as e:
            raise ValueError('Missing committed source path: ' + path) from e
        if info[0] not in ('100644', '100755'):
            raise ValueError('Unsupported source path mode (symlinks are not followed): ' + path)
        return info

    def _request(self, process, oid):
        if not re.fullmatch(r'[a-f0-9]{40}', oid):
            raise ValueError('Invalid Git object ID')
        key = oid.encode('ascii')
        process.stdin.write(key + b'\n')
        process.stdin.flush()
        header = process.stdout.readline().split()
        if header == [key, b'missing']:
            raise ValueError('Missing committed Git blob: ' + oid)
        if len(header) != 3 or header[:2] != [key, b'blob'] or not header[2].isdigit():
            raise ValueError('Invalid Git blob response: ' + oid)
        size = int(header[2])
        if self._sizes.setdefault(oid, size) != size:
            raise ValueError('Inconsistent Git blob size: ' + oid)
        return size

    def _size(self, oid):
        if oid not in self._sizes:
            if self._metadata is None:
                self._metadata = self._batch('--batch-check')
            return self._request(self._metadata, oid)
        return self._sizes[oid]

    def info(self, path, commit):
        mode, oid = self._entry(path, commit)
        return mode, oid, self._size(oid)

    def read(self, path, commit):
        _, oid = self._entry(path, commit)
        size = self._request(self._process, oid)
        body = self._process.stdout.read(size)
        if len(body) != size or self._process.stdout.read(1) != b'\n':
            raise ValueError('Truncated Git blob')
        return body

    def sha256(self, path, commit):
        _, oid = self._entry(path, commit)
        size = self._request(self._process, oid)
        digest = hashlib.sha256()
        remaining = size
        while remaining:
            block = self._process.stdout.read(min(65536, remaining))
            if not block:
                raise ValueError('Truncated Git blob')
            digest.update(block)
            remaining -= len(block)
        if self._process.stdout.read(1) != b'\n':
            raise ValueError('Invalid Git blob terminator')
        return digest.hexdigest()

    def close(self):
        self._trees.clear()
        for process in (self._process, self._metadata):
            if process is None:
                continue
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            process.stdout.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
