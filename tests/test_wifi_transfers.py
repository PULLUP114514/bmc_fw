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
