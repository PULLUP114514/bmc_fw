import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import wifi_files as files


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / '本机'
        self.client = files.Client('http://localhost', 'test')
        self.addCleanup(self.client.close)
        self.client._burst_size = files.FRAME_SIZE
        self.data = bytes(range(256)) * 300
        self.client.stat = lambda path: dict(size=len(self.data))

    def read(self, requests):
        return [(self.data[pos:pos+n], pos+n, n) for _, _, pos, n in requests]

    def test_preserves_destination_after_first_or_later_batch_failure(self):
        for batch in (1, 2):
            with self.subTest(batch=batch):
                self.path.write_bytes(b'original')
                calls = 0

                def fail(requests):
                    nonlocal calls
                    calls += 1
                    if calls == batch:
                        raise RuntimeError('no reply')
                    return self.read(requests)

                self.client.batch = fail
                with self.assertRaisesRegex(RuntimeError, 'no reply'):
                    self.client.get('/remote', self.path)
                self.assertEqual(self.path.read_bytes(), b'original')
                self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_sync_failure_and_growth(self):
        self.client.batch = self.read
        self.path.write_bytes(b'original')
        with patch.object(os, 'fsync', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.client.get('/remote', self.path)
        with patch.object(self.client, 'stat', side_effect=[dict(size=3), dict(size=4)]), \
                self.assertRaisesRegex(RuntimeError, '改变'):
            self.client.get('/remote', self.path)
        self.assertEqual(self.path.read_bytes(), b'original')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_success_empty_and_nonempty(self):
        self.client.batch = self.read
        self.path.touch(mode=0o640)
        for self.data in (self.data, b''):
            self.assertEqual(self.client.get('/remote', self.path), len(self.data))
            self.assertEqual(self.path.read_bytes(), self.data)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.local = Path(self.temp.name) / '本机'
        self.local.write_bytes(os.urandom(76800))
        self.remote = Path(self.temp.name) / '远端'
        self.remote.write_bytes(b'original')
        self.client = files.Client('http://localhost', 'test')
        self.addCleanup(self.client.close)
        self.client._burst_size = files.FRAME_SIZE
        self.client.call = self.call
        self.client.batch = self.batch
        self.client.stat = lambda p: dict(size=os.stat(p).st_size)
        self.fault = None
        self.calls = 0

    def call(self, op, path, count=0, data=b''):
        self.assertNotEqual(path, os.fsencode(self.remote))
        if op == files.CREATE_EXCL:
            with open(path, 'xb'):
                pass
        elif op == files.REMOVE:
            os.unlink(path)
        elif op == files.RENAME:
            self.assertEqual(count, len(data))
            self.assertEqual(data, os.fsencode(self.remote))
            os.replace(path, data)
            if self.fault == 'commit':
                raise RuntimeError('no reply')
        else:
            self.fail('unexpected operation')

    def batch(self, requests):
        self.calls += 1
        for op, path, offset, count, data in requests:
            self.assertEqual(op, files.WRITE)
            self.assertNotEqual(path, os.fsencode(self.remote))
            with open(path, 'r+b') as stream:
                stream.seek(offset)
                self.assertEqual(stream.write(data), count)
            if self.calls == self.fault:
                raise RuntimeError('no reply')

    def test_interrupted_upload_keeps_original_and_cleans_staging(self):
        for self.fault in (1, 2):
            self.calls = 0
            with self.assertRaisesRegex(RuntimeError, 'no reply'):
                self.client.put(self.local, self.remote)
            self.assertEqual(self.remote.read_bytes(), b'original')
            self.assertEqual(set(self.remote.parent.iterdir()), {self.remote, self.local})

    def test_first_read_fails_and_collision_is_not_removed(self):
        original = open
        def unreadable(path, mode):
            source = original(path, mode)
            if mode == 'rb':
                source.read = lambda size: (_ for _ in ()).throw(OSError('read error'))
            return source

        with patch('builtins.open', unreadable), self.assertRaisesRegex(OSError, 'read error'):
            self.client.put(self.local, self.remote)
        self.assertEqual(self.remote.read_bytes(), b'original')
        self.assertEqual(set(self.remote.parent.iterdir()), {self.remote, self.local})
        other = self.remote.with_name('.epass-upload-abc')
        other.write_bytes(b'other')
        with patch.object(files.secrets, 'token_hex', return_value='abc'), self.assertRaises(FileExistsError):
            self.client.put(self.local, self.remote)
        self.assertEqual(other.read_bytes(), b'other')

    def test_lost_commit_reply_never_deletes_new_file(self):
        self.fault = 'commit'
        with self.assertRaisesRegex(RuntimeError, 'no reply'):
            self.client.put(self.local, self.remote)
        self.assertEqual(self.remote.read_bytes(), self.local.read_bytes())

    def test_regular_and_empty(self):
        for data in (self.local.read_bytes(), b''):
            self.local.write_bytes(data)
            self.assertEqual(self.client.put(self.local, self.remote), len(data))
            self.assertEqual(self.remote.read_bytes(), data)
