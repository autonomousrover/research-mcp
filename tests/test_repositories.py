"""Check lazy object metadata against immutable, disposable Git snapshots."""
from contextlib import closing
import hashlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fixtures import fixture, commit, git
from research_mcp import catalog
from research_mcp.repositories import GitReader


class EagerReader(GitReader):
    """Reference behavior of the original full-tree size enumeration."""
    def tree(self, commit):
        items = {}
        for line in self.git('ls-tree', '-rlz', self.resolve(commit)).split(b'\0'):
            if line:
                head, path = line.split(b'\t', 1)
                mode, kind, oid, size = head.split()
                if kind == b'blob':
                    items[path.decode()] = (mode.decode(), oid.decode(), int(size))
        return items

    def info(self, path, commit):
        return self.tree(commit)[path]

    def read(self, path, commit):
        return self.git('show', commit + ':' + path)

    def sha256(self, path, commit):
        return hashlib.sha256(self.read(path, commit)).hexdigest()


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.config, self.repos, self.published = fixture(tmp)
        self.root = self.repos['docs']
        self.url = self.config['sources']['docs']['repository']
        self.raw = b'\x00hdr blob 777\n\xff' * 16000
        (self.root / 'blob one.bin').write_bytes(self.raw)
        (self.root / 'blob two.bin').write_bytes(self.raw)
        (self.root / 'empty').touch()
        (self.root / 'symlink').symlink_to('blob one.bin')
        self.old = commit(self.root)
        (self.root / 'next.txt').write_text('second snapshot')
        self.pin = commit(self.root)

    def remove_fixture_blob(self, path):
        oid = git(self.root, 'rev-parse', self.pin + ':' + path)
        (self.root / '.git' / 'objects' / oid[:2] / oid[2:]).unlink()

    def test_catalog_bytes_match_eager_reader_even_with_binary_reference(self):
        self.config['include'].append(dict(source='docs', path='blob one.bin'))
        with patch.object(catalog, 'GitReader', EagerReader):
            legacy = catalog.build_catalog(self.config, self.repos)
        current = catalog.build_catalog(self.config, self.repos)
        self.assertEqual(catalog.encoded(legacy), catalog.encoded(current))
        self.assertEqual(current['sources']['lab']['commit'], self.published)

    def test_unrelated_unavailable_blob_does_not_prevent_export_or_path_listing(self):
        baseline = catalog.build_catalog(self.config, self.repos)
        self.remove_fixture_blob('blob one.bin')
        with closing(GitReader(self.root, self.url)) as reader:
            tree = reader.tree(self.pin)
            self.assertIn('blob one.bin',tree)
            self.assertIn('blob two.bin',sorted(tree))
            with self.assertRaisesRegex(ValueError, 'missing|Missing'):
                reader.info('blob one.bin',self.pin)
            self.assertEqual(reader.read('next.txt',self.pin),b'second snapshot')
        self.assertEqual(catalog.build_catalog(self.config, self.repos),baseline)

    def test_shared_oid_size_cached_across_paths_and_commits(self):
        oid = git(self.root,'rev-parse',self.pin+':blob one.bin')
        with closing(GitReader(self.root,self.url)) as reader:
            expected=('100644',oid,len(self.raw))
            self.assertEqual(reader.tree(self.old)['blob one.bin'],expected)
            self.assertEqual(reader.read('blob one.bin',self.old),self.raw)
            self.assertEqual(reader.sha256('blob two.bin',self.pin),hashlib.sha256(self.raw).hexdigest())
            self.assertEqual(reader.read('empty',self.pin),b'')
            self.remove_fixture_blob('blob one.bin')
            self.assertEqual(reader.info('blob two.bin',self.pin),expected)
            with self.assertRaises(ValueError):
                reader.read('blob one.bin',self.pin)
            self.assertEqual(reader.read('empty',self.old),b'')

    def test_missing_and_symlink_selection_fail_and_close_all_readers(self):
        self.remove_fixture_blob('blob one.bin')
        for path, reason in [('blob two.bin','missing|Missing'),('absent','Missing committed'),('symlink','symlinks')]:
            with self.subTest(path=path):
                self.config['include']=[dict(source='docs',path=path)]
                started=[]
                base=subprocess.Popen
                def spawn(args,**kw):
                    proc=base(args,**kw)
                    if 'cat-file' in args:
                        started.append(proc)
                    return proc
                with patch.object(subprocess,'Popen',side_effect=spawn):
                    with self.assertRaisesRegex(ValueError,reason):
                        catalog.build_catalog(self.config,self.repos)
                self.assertTrue(started)
                for proc in started:
                    self.assertIsNotNone(proc.poll())
                    self.assertTrue(proc.stdin.closed)
                    self.assertTrue(proc.stdout.closed)
