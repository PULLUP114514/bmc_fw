import errno
import json
import importlib.util
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

BMC = Path(__file__).resolve().parents[1]
WORKSPACE = BMC.parent.parent if BMC.parent.name == 'packages' else BMC.parent
spec = importlib.util.spec_from_file_location('wifi_files', BMC / 'tools/wifi_files.py')
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)


class DirectTests(unittest.TestCase):
    def test_direct_crc(self):
        client = files.Client('http://localhost', 'test')
        client._request = Mock(return_value=b'{"bytes":9,"crc32":3421780262}')
        client.benchmark(b'123456789')
        client._request.assert_called_once_with('/v1/benchmark', b'123456789', 128)
        for data in (b'123456788', b'12345678'):
            with self.assertRaises(RuntimeError):
                client.benchmark(data)
        for size in (0, 262145):
            with self.assertRaises(ValueError):
                client.benchmark(bytes(size))


@unittest.skipUnless(shutil.which('cc'), 'host compiler unavailable')
class FileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.build.name) / 'epnfiles'
        cls.capacity_assets = Path(cls.build.name) / 'capacity-assets'
        cls.reload_log = Path(cls.build.name) / 'reload.log'
        cls.reload_command = Path(cls.build.name) / 'epassctl'
        cls.reload_command.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "' + str(cls.reload_log) + '"\n')
        cls.reload_command.chmod(0o755)
        cls.app_command = Path(cls.build.name) / 'app_360'
        cls.menu_socket = str(Path(cls.build.name) / 'menu.sock')
        cls.app_command.write_text('#!/bin/sh\n[ "$1" = version ] || exit 2\nprintf \'APP_VERSION=test"version\\nCOMPILE_TIME=test\\\\date\\n\'\n')
        cls.app_command.chmod(0o755)
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
                        '-DEPASS_TEST_VOLUME="."', '-DUPLOAD_TIMEOUT=2',
                        '-DEPASS_ASSETS_PATH="' + str(cls.capacity_assets) + '"',
                        '-DEPASSCTL_PATH="' + str(cls.reload_command) + '"',
                        '-DEPASS_APP_PATH="' + str(cls.app_command) + '"',
                        '-DMENU_SOCKET="' + cls.menu_socket + '"',
                        str(WORKSPACE / 'buildroot-next/board/rhodesisland/epass-next/src/epnfiles.c'),
                        '-o', str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.start_service()

    def start_service(self):
        self.process = subprocess.Popen([str(self.binary), '--stdio'], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.root)
        self.serial = 0

    def tearDown(self):
        self.process.stdin.close()
        self.assertEqual(self.process.wait(timeout=5), 0)
        self.assertEqual(self.process.stderr.read(), b'')
        self.process.stdout.close()
        self.process.stderr.close()
        self.temp.cleanup()

    def exchange(self, packet, serial=None, epoch=123):
        if serial is None:
            self.serial += 1
            serial = self.serial
        envelope = struct.pack('<II', epoch, serial)
        body = envelope + packet
        self.process.stdin.write(struct.pack('<I', len(body)) + body)
        self.process.stdin.flush()
        prefix = self.process.stdout.read(4)
        self.assertEqual(len(prefix), 4)
        length, = struct.unpack('<I', prefix)
        reply = self.process.stdout.read(length)
        self.assertEqual(reply[:8], envelope)
        return reply[8:]

    def request(self, operation, path, offset=0, count=0, data=b''):
        path = os.fsencode(path)
        return files.HEADER.pack(files.MAGIC, 1, operation, 1, 0, offset, count, len(path)) + path + data

    def result(self, packet):
        body = self.exchange(packet)
        return files.HEADER.unpack_from(body), body[32:]

    def test_staged_upload(self):
        paths = [self.root / folder / '.epass-upload-abc' for folder in ('a', 'b')]
        stage = self.root / '.epass-upload'
        target = paths[0].with_name('成品')
        for i, path in enumerate(paths):
            path.parent.mkdir()
            self.assertEqual(self.result(self.request(11, path))[0][4], 0)
            self.assertEqual(self.result(self.request(11, path))[0][4], errno.EEXIST)
            self.assertEqual(self.result(self.request(files.WRITE, path, count=1, data=bytes([i])))[0][4], 0)
            self.assertFalse(path.exists())
        self.assertEqual(len(list(stage.iterdir())), 2)
        self.assertNotIn(b'.epass-upload', self.result(self.request(4, self.root, count=512))[1])
        target.write_bytes(b'old')
        dest = os.fsencode(target)
        self.assertEqual(self.result(self.request(files.RENAME, paths[1], count=len(dest), data=dest))[0][4], errno.EINVAL)
        self.assertEqual(target.read_bytes(), b'old')
        self.assertEqual(self.result(self.request(files.READ, paths[0], count=1))[1], b'\0')
        self.assertEqual(self.result(self.request(files.RENAME, paths[0], count=len(dest), data=dest))[0][4], 0)
        self.assertEqual(target.read_bytes(), b'\0')
        self.assertEqual(self.result(self.request(files.READ, paths[1], count=1))[1], b'\1')
        self.assertEqual(self.result(self.request(files.REMOVE, paths[1]))[0][4], 0)
        self.assertEqual(list(stage.iterdir()), [])

    def test_staging_identity(self):
        path = self.root / '.epass-upload-f'
        stage = self.root / '.epass-upload'
        user = self.root / 'other'
        user.mkdir()
        stage.symlink_to(user)
        self.assertNotEqual(self.result(self.request(11, path))[0][4], 0)
        self.assertEqual(list(user.iterdir()), [])
        stage.unlink()
        (user / stage.name).mkdir()
        self.assertIn(b'.epass-upload', self.result(self.request(4, user, count=512))[1])
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        part, = stage.iterdir()
        part.unlink()
        part.write_bytes(b'replacement')
        self.assertEqual(self.result(self.request(files.REMOVE, path))[0][4], errno.ESTALE)
        self.assertEqual(part.read_bytes(), b'replacement')

    def test_staging_recovery(self):
        stage = self.root / '.epass-upload'
        path = self.root / '.epass-upload-1'
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.stderr.close()
        self.assertEqual(len(list(stage.iterdir())), 1)
        old = self.root / '.epass-upload-2'
        old.write_bytes(b'old')
        link = stage / 'part-0123456789abcdef'
        link.symlink_to(old)
        (stage / 'other').touch()
        self.start_service()
        self.assertEqual(self.result(self.request(11, old))[0][4], errno.EEXIST)
        self.assertEqual(set(stage.iterdir()), {link, stage / 'other'})
        self.assertEqual(old.read_bytes(), b'old')
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        time.sleep(2.1)
        self.assertEqual(self.result(self.request(files.WRITE, path, count=1, data=b'x'))[0][4], errno.ENOENT)
        self.assertFalse(path.exists())
        self.assertEqual(set(stage.iterdir()), {link, stage / 'other'})

    def test_staging_limit_and_cleanup(self):
        paths = [self.root / f'.epass-upload-{i:x}' for i in range(17)]
        for path in paths[:16]:
            self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        self.assertEqual(self.result(self.request(11, paths[-1]))[0][4], errno.ENOSPC)
        self.assertEqual(self.result(self.request(files.REMOVE, paths[0]))[0][4], 0)
        self.assertEqual(self.result(self.request(11, paths[-1]))[0][4], 0)
        self.assertEqual(self.result(self.request(files.WRITE, paths[0], count=1, data=b'x'))[0][4], errno.ENOENT)
        self.assertFalse(paths[0].exists())
        stage = self.root / '.epass-upload'
        parts = list(stage.iterdir())
        self.assertEqual(len(parts), 16)
        for part in parts:
            self.assertRegex(part.name, r'^part-[0-9a-f]{16}$')
        self.process.stdin.close()
        self.assertEqual(self.process.wait(timeout=5), 0)
        self.assertEqual(list(stage.iterdir()), [])

    def test_staging_replaced_parent_and_failure(self):
        folder = self.root / 'folder'
        folder.mkdir()
        path = folder / '.epass-upload-1234'
        dest = folder / 'dest'
        target = os.fsencode(dest)
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        self.assertEqual(self.result(self.request(files.WRITE, path, count=3, data=b'abc'))[0][4], 0)
        self.assertEqual(self.result(self.request(1, path))[0][4], 0)
        dest.mkdir()
        rename = self.request(files.RENAME, path, count=len(target), data=target)
        self.assertNotEqual(self.result(rename)[0][4], 0)
        self.assertEqual(self.result(self.request(files.READ, path, count=3))[1], b'abc')
        folder.rename(self.root / 'previous')
        folder.mkdir()
        dest.write_bytes(b'untouched')
        self.assertEqual(self.result(rename)[0][4], errno.ESTALE)
        self.assertEqual(dest.read_bytes(), b'untouched')
        self.assertEqual(self.result(self.request(files.REMOVE, path))[0][4], 0)
        self.assertEqual(list((self.root / '.epass-upload').iterdir()), [])

    def test_staging_names_and_timeout_refresh(self):
        for suffix in ('', 'a' * 17, 'A', 'x1'):
            path = self.root / ('.epass-upload-' + suffix)
            self.assertEqual(self.result(self.request(11, path))[0][4], 0)
            self.assertTrue(path.is_file())
        path = self.root / ('.epass-upload-' + 'a' * 16)
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        time.sleep(1.1)
        self.assertEqual(self.result(self.request(files.WRITE, path, count=1, data=b'x'))[0][4], 0)
        for _ in range(2):
            time.sleep(1.1)
            self.assertEqual(self.result(self.request(files.READ, path, count=1))[1], b'x')
        self.assertEqual(self.result(self.request(files.REMOVE, path))[0][4], 0)

    def test_staging_respects_user_entries(self):
        marker = self.root / '.epass-upload'
        marker.write_bytes(b'old')
        path = self.root / '.epass-upload-f'
        with self.subTest('existing file is not a staging directory'):
            self.assertIn(b'.epass-upload', self.result(self.request(4, self.root, count=512))[1])
            self.assertNotEqual(self.result(self.request(11, path))[0][4], 0)
            self.assertEqual(marker.read_bytes(), b'old')
        marker.unlink()
        self.assertEqual(self.result(self.request(11, path))[0][4], 0)
        with self.subTest('a logical file and folder cannot share a name'):
            self.assertEqual(self.result(self.request(5, path))[0][4], errno.EEXIST)
            self.assertFalse(path.exists())

    def test_offset_io_errors_and_sparse_file(self):
        path = self.root / '中文.bin'
        data = bytes(range(256)) * 5
        info, _ = self.result(self.request(files.WRITE, path, 17, len(data), data))
        self.assertEqual((info[4], info[5], info[6]), (0, 17 + len(data), len(data)))
        self.assertEqual(path.read_bytes(), b'\0' * 17 + data)
        info, actual = self.result(self.request(files.READ, path, 10, 1900))
        self.assertEqual(info[4], 0)
        self.assertEqual(actual, b'\0' * 7 + data)
        info, data = self.result(self.request(files.READ, path, 9999, 100))
        self.assertEqual((info[4], data), (0, b''))
        info, _ = self.result(self.request(files.READ, self.root / 'missing', count=1))
        self.assertEqual(info[4], errno.ENOENT)
        info, _ = self.result(self.request(files.TRUNCATE, path, (1 << 32) + 9))
        self.assertEqual(info[4], 0)
        self.assertEqual(path.stat().st_size, (1 << 32) + 9)
        self.result(self.request(files.TRUNCATE, path, 0))
        self.assertEqual(path.stat().st_size, 0)

    def test_settings_forward_only_one_field(self):
        for packet in (self.request(19, '/wrong'), self.request(19, '/', 1),
                       self.request(19, '/', count=1, data=b'x')):
            self.assertEqual(self.result(packet)[0][4], errno.EINVAL)
        values = bytes([7, 1, 0, 1, 2, 3, 1, 0])
        received = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
            server.bind(self.menu_socket)
            server.listen()
            server.settimeout(3)
            def menu():
                for _ in range(2):
                    conn, _ = server.accept()
                    with conn:
                        received.append(conn.recv(64))
                        conn.sendall(bytes(4) + values)
            thread = threading.Thread(target=menu, daemon=True)
            thread.start()
            for data in (b'', b'\x00\x07'):
                header, payload = self.result(self.request(19, '/', count=len(data), data=data))
                self.assertEqual((header[4:7], payload), ((0, 0, 8), values))
            thread.join(3)
        self.assertEqual(received, [struct.pack('<IBB', 23, 255, 0), struct.pack('<IBB', 23, 0, 7)])

    def test_live_material_capacity(self):
        with tempfile.TemporaryDirectory(dir=self.build.name) as directory:
            self.capacity_assets.symlink_to(directory, target_is_directory=True)
            try:
                header, payload = self.result(self.request(14, '/'))
                self.assertEqual((header[4], header[5], header[6]), (0, 0, len(payload)))
                response = json.loads(payload)
                fs = os.statvfs(directory)
                unit = fs.f_frsize or fs.f_bsize
                self.assertEqual(response['nand']['blockBytes'], unit)
                self.assertLessEqual(response['nand']['availableBytes'], fs.f_blocks * unit)
                self.assertEqual(response['nand']['availableBytes'] % unit, 0)
                if not os.path.ismount('/sd'):
                    self.assertIsNone(response['sd'])
                for packet in (self.request(14, '/tmp'), self.request(14, '/', offset=1),
                               self.request(14, '/', count=1)):
                    self.assertEqual(self.result(packet)[0][4], errno.EINVAL)
            finally:
                self.capacity_assets.unlink()
        header, payload = self.result(self.request(14, '/'))
        self.assertEqual((header[4], payload), (errno.ENOENT, b''))

    def test_live_device_info_and_fixed_reload(self):
        info, body = self.result(self.request(9, '/'))
        self.assertEqual(info[4], 0)
        self.assertEqual(info[6], len(body))
        values = json.loads(body)
        self.assertTrue(all(isinstance(value, str) for value in values.values()))
        self.assertEqual(values['kernel'], os.uname().release)
        self.assertEqual(values['rootfs'], Path('/etc/os-release').read_text())
        self.assertEqual(values['app'], 'APP_VERSION=test"version\nCOMPILE_TIME=test\\date')
        self.assertGreater(int(values['nand_total_bytes']), 0)
        self.assertLessEqual(len(body), 1916)
        before = self.reload_log.read_text() if self.reload_log.exists() else ''
        request = self.request(10, '/')
        first = self.exchange(request, serial=99)
        self.assertEqual(files.HEADER.unpack_from(first)[4], 0)
        self.assertEqual(first[32:], b'')
        self.assertEqual(first, self.exchange(request, serial=99))
        self.assertEqual(self.reload_log.read_text(), before + 'prts reload_assets\n')
        for op in (9, 10):
            for packet in (self.request(op, '/bad'), self.request(op, '/', offset=1),
                           self.request(op, '/', count=1), self.request(op, '/', data=b'bad')):
                result, _ = self.result(packet)
                self.assertEqual(result[4], errno.EINVAL)
        self.assertEqual(self.reload_log.read_text(), before + 'prts reload_assets\n')

    def test_command_output_bounds_timeout_and_failure(self):
        original_app = self.app_command.read_text()
        original_reload = self.reload_command.read_text()
        try:
            self.app_command.write_text('#!/bin/sh\nprintf "%0300d" 0\n')
            info, body = self.result(self.request(9, '/'))
            self.assertEqual((info[4], body), (errno.EMSGSIZE, b''))
            self.app_command.write_text('#!/bin/sh\nexec sleep 30\n')
            info, body = self.result(self.request(9, '/'))
            self.assertEqual(info[4], 0)
            self.assertEqual(json.loads(body)['app'], '')
            self.reload_command.write_text('#!/bin/sh\nexit 7\n')
            info, body = self.result(self.request(10, '/'))
            self.assertEqual((info[4], body), (errno.EIO, b''))
        finally:
            self.app_command.write_text(original_app)
            self.reload_command.write_text(original_reload)

    def test_rename_duplicate_and_epoch(self):
        source, target = self.root / 'a', self.root / 'b'
        source.write_bytes(b'x')
        target_bytes = os.fsencode(target)
        packet = self.request(files.RENAME, source, count=len(target_bytes), data=target_bytes)
        first = self.exchange(packet, serial=9)
        second = self.exchange(packet, serial=9)
        self.assertEqual(first, second)
        self.assertEqual(files.HEADER.unpack_from(first)[4], 0)
        self.assertEqual(target.read_bytes(), b'x')
        third = self.exchange(packet, serial=9, epoch=124)
        self.assertEqual(files.HEADER.unpack_from(third)[4], errno.ENOENT)
        remove = self.request(files.REMOVE, target)
        first = self.exchange(remove, serial=10)
        self.assertEqual(first, self.exchange(remove, serial=10))
        self.assertFalse(target.exists())

    def test_malformed_frames_do_not_write(self):
        path = self.root / 'invalid'
        packet = self.request(files.WRITE, path, count=3, data=b'ab')
        info, _ = self.result(packet)
        self.assertEqual(info[4], errno.EINVAL)
        self.assertFalse(path.exists())
        packet = self.request(files.WRITE, path, count=1, data=b'a')
        for invalid in (b'bad', b'XXXX' + packet[4:], packet[:16] + struct.pack('<Q', 1 << 63) + packet[24:]):
            info, _ = self.result(invalid)
            self.assertEqual(info[4], errno.EINVAL)
        self.assertFalse(path.exists())
        info, _ = self.result(self.request(files.READ, self.root, count=10))
        self.assertEqual(info[4], errno.EINVAL)

    def test_http_client_roundtrip_and_directory_pagination(self):
        test = self
        batch_frames = []
        capability_queries = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self):
                test.assertEqual(self.path, '/v1/capabilities')
                test.assertEqual(self.headers.get('Authorization'), 'Bearer test')
                capability_queries.append(self.path)
                body = b'{"files_burst_size":7168}'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                test.assertIn(self.path, ('/v1/files', '/v1/files/batch'))
                test.assertEqual(self.headers.get('Authorization'), 'Bearer test')
                body = self.rfile.read(int(self.headers['Content-Length']))
                if self.path.endswith('/batch'):
                    frames, = struct.unpack_from('<H', body)
                    lengths = struct.unpack_from('<' + 'H' * frames, body, 2)
                    reply, position = b'', 2 + frames * 2
                    batch_frames.append([])
                    for length in lengths:
                        packet = body[position:position + length]
                        _, _, op, _, _, _, count, _ = files.HEADER.unpack_from(packet)
                        batch_frames[-1].append((op, length, count))
                        result = test.exchange(packet)
                        reply += struct.pack('<H', len(result)) + result
                        position += length
                        if files.HEADER.unpack_from(result)[4]:
                            break
                else:
                    test.assertLessEqual(len(body), files.FRAME_SIZE)
                    reply = test.exchange(body)
                self.send_response(200)
                self.send_header('Content-Length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *_):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = files.Client(f'http://127.0.0.1:{server.server_port}', 'test')
        try:
            folder = self.root / '远端'
            client.call(files.MKDIR, folder)
            data = os.urandom(16 * 7136 + 67)
            local, remote, downloaded = self.root / 'local', folder / ('data' * 25 + '.bin'), self.root / 'download'
            local.write_bytes(data)
            self.assertEqual(client.put(local, remote), len(data))
            self.assertEqual(client.stat(remote)['size'], len(data))
            self.assertEqual(client.get(remote, downloaded), len(data))
            self.assertEqual(downloaded.read_bytes(), data)
            self.assertEqual(remote.read_bytes(), data)
            self.assertEqual(len(batch_frames[0]), 16)
            self.assertTrue(all(n == 7168 for _, n, _ in batch_frames[0]))
            read_groups = batch_frames[2:]
            self.assertEqual([len(group) for group in read_groups], [16, 1])
            self.assertGreater(sum(n for _, n, _ in read_groups[0]), 1024)
            self.assertLessEqual(2 + sum(n + 2 for _, n, _ in read_groups[0]), 4096)
            self.assertEqual([count for group in read_groups for _, _, count in group], [7136] * 16 + [67])
            self.assertEqual(capability_queries, ['/v1/capabilities'])
            batch_frames.clear()
            reads = [(files.READ, remote, 5, 1), (files.READ, remote, 6, 2001)]
            self.assertEqual([r[0] for r in client.batch(reads)], [data[5:6], data[6:2007]])
            self.assertEqual([[count for _, _, count in batch] for batch in batch_frames], [[1, 2001]])
            local.write_bytes(b'short')
            client.put(local, remote)
            self.assertEqual(remote.read_bytes(), b'short')
            for i in range(140):
                (folder / (str(i) + '-abcdefghijklmnopqrstuvwxyz')).touch()
            self.assertEqual(set(client.list(folder)), {p.name for p in folder.iterdir()})
            empty = self.root / 'empty'
            empty.touch()
            client.put(empty, remote)
            self.assertEqual(remote.stat().st_size, 0)
            client.call(files.REMOVE, remote)
            with self.assertRaises(FileNotFoundError):
                client.stat(remote)
            with self.assertRaises(FileNotFoundError):
                client.batch([(files.WRITE, folder / 'missing-parent/file', 0, 1, b'a'),
                              (files.WRITE, folder / 'must-not-exist', 0, 1, b'a')])
            self.assertFalse((folder / 'must-not-exist').exists())
        finally:
            client.close()
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    def test_batch_reply_faults_and_request_boundaries(self):
        client = files.Client('http://127.0.0.1:1', 'test')
        with patch.object(client, '_request', return_value=b'{"files_burst_size":4032}'):
            self.assertEqual(client.burst_size, 4032)

        def first_reply(_endpoint, body, _limit):
            frames, length = struct.unpack_from('<HH', body)
            fields = list(files.HEADER.unpack_from(body, 2 + frames * 2))
            self.assertGreaterEqual(length, 32)
            fields[5], fields[6], fields[7] = 3, 3, 0
            result = files.HEADER.pack(*fields) + b'abc'
            return struct.pack('<H', len(result)) + result

        requests = [(files.READ, '/a', 0, 3), (files.READ, '/b', 0, 3)]
        try:
            with patch.object(client, '_request', side_effect=first_reply):
                with self.assertRaisesRegex(RuntimeError, '回复缺失'):
                    client.batch(requests)
            with patch.object(client, '_request', side_effect=lambda *args: first_reply(*args) + b'\0\0'):
                with self.assertRaisesRegex(RuntimeError, '结果可能未知'):
                    client.batch(requests)
            with patch.object(client, '_request', return_value=b'\xff\x7f'):
                with self.assertRaisesRegex(RuntimeError, '长度错误'):
                    client.batch(requests)
            with patch.object(client, '_request') as network:
                with self.assertRaises(ValueError):
                    client.batch([(files.READ, '/' + 'a' * 600, 0, 3)] * 7)
                with self.assertRaises(ValueError):
                    client.batch([(files.READ, '/' + 'a' * 1916, 0, 3)])
                with self.assertRaises(ValueError):
                    client.call(files.READ, '/a', count=files.DATA_SIZE + 1)
                with self.assertRaises(ValueError):
                    client.call(files.WRITE, '/a', count=files.DATA_SIZE, data=b'x' * files.DATA_SIZE)
                with self.assertRaises(ValueError):
                    client.batch([(files.READ, '/a', 0, 4001)])
                with self.assertRaises(ValueError):
                    client.batch([(files.WRITE, '/a', 0, 4000, b'x' * 4000)])
                network.assert_not_called()
            with self.assertRaises(ValueError):
                client.batch([])
            with self.assertRaises(ValueError):
                client.batch(requests * 9)
        finally:
            client.close()

    def test_negotiated_size_bounds_and_cache(self):
        for announced, expected in [(1948, 1948), (5000, 5000), (12288, 12288), (16384, 12288), (True, None),
                                    ('7168', None), (None, None), (1947, None), (65536, None)]:
            with self.subTest(announced=announced):
                client = files.Client('http://127.0.0.1:1', 'test')
                with patch.object(client, '_request', return_value=json.dumps({'files_burst_size': announced})) as get:
                    if expected is None:
                        with self.assertRaisesRegex(ValueError, '帧长度无效'):
                            _ = client.burst_size
                    else:
                        self.assertEqual((client.burst_size, client.burst_size), (expected, expected))
                    get.assert_called_once_with('/v1/capabilities', None, 4096)

    def test_http_headers_and_body_share_one_send(self):
        connection = files._Connection('127.0.0.1', 1)
        connection.sock = Mock()
        connection.request('POST', '/v1/files/batch', b'binary\0data', {'Authorization': 'Bearer test'})
        connection.sock.sendall.assert_called_once()
        packet = connection.sock.sendall.call_args.args[0]
        self.assertIn(b'Content-Length: 11\r\n', packet)
        self.assertTrue(packet.endswith(b'\r\n\r\nbinary\0data'))
        connection.close()


if __name__ == '__main__':
    unittest.main()
