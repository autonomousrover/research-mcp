"""Explicit Git snapshot reads. Working-tree contents never supply evidence."""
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


class GitReader:
    def __init__(self, root, repository):
        self.root = Path(root).resolve()
        self.repository = normalize_url(repository)
        actual = self.git('remote', 'get-url', 'origin').decode().strip()
        if normalize_url(actual) != self.repository:
            raise ValueError('Repository identity mismatch: ' + self.repository)
        self._trees = {}
        self._commits = {}
        self._process = subprocess.Popen(['git', '--no-replace-objects', '-C', str(self.root), 'cat-file', '--batch'],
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
            for row in self.git('ls-tree', '-rlz', commit).split(b'\0'):
                if not row:
                    continue
                head, path = row.split(b'\t', 1)
                mode, kind, oid, size = head.split()
                if kind == b'blob':
                    items[path.decode()] = (mode.decode(), oid.decode(), int(size))
            self._trees[commit] = items
        return self._trees[commit]

    def info(self, path, commit):
        safe_path(path)
        try:
            info = self.tree(commit)[path]
        except KeyError as e:
            raise ValueError('Missing committed source path: ' + path) from e
        if info[0] not in ('100644', '100755'):
            raise ValueError('Unsupported source path mode (symlinks are not followed): ' + path)
        return info

    def read(self, path, commit):
        _, oid, size = self.info(path, commit)
        self._process.stdin.write((oid + '\n').encode())
        self._process.stdin.flush()
        header = self._process.stdout.readline().split()
        if len(header) != 3 or header[1] != b'blob' or int(header[2]) != size:
            raise ValueError('Invalid Git blob response')
        body = self._process.stdout.read(size)
        if len(body) != size or self._process.stdout.read(1) != b'\n':
            raise ValueError('Truncated Git blob')
        return body

    def sha256(self, path, commit):
        _, oid, size = self.info(path, commit)
        self._process.stdin.write((oid + '\n').encode())
        self._process.stdin.flush()
        header = self._process.stdout.readline().split()
        if len(header) != 3 or header[1] != b'blob' or int(header[2]) != size:
            raise ValueError('Invalid Git blob response')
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
        self._process.stdin.close()
        self._process.stdout.close()
        self._process.wait()
