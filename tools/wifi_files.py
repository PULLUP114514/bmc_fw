#!/usr/bin/env python3
"""Wi-Fi 文件原语客户端；传输失败不自动重试修改操作。"""
import argparse
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import tempfile
import struct
import zlib
from urllib.parse import urlsplit

MAGIC = 0x31534645
HEADER = struct.Struct('<IHHIIQII')
FRAME_SIZE = 1948
DATA_SIZE = FRAME_SIZE - HEADER.size
MAX_BURST_FRAME = 12288
STAT, READ, WRITE, LIST, MKDIR, REMOVE, RENAME, TRUNCATE, DEVINFO, RELOAD_ASSETS, CREATE_EXCL = range(1, 12)


class _Connection(http.client.HTTPConnection):
    def connect(self):
        super().connect()
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    def request(self, method, url, body=None, headers=None, *, encode_chunked=False):
        self._packet_parts = []
        try:
            super().request(method, url, body, headers or {}, encode_chunked=encode_chunked)
            packet = b''.join(self._packet_parts)
        finally:
            self._packet_parts = None
        super().send(packet)

    def send(self, data):
        parts = getattr(self, '_packet_parts', None)
        if parts is None:
            return super().send(data)
        parts.append(data)


class Client:
    def __init__(self, url, token):
        parsed = urlsplit(url)
        if parsed.scheme != 'http' or not parsed.hostname or parsed.path not in ('', '/'):
            raise ValueError('URL 应为 http://设备IP[:端口]')
        self.connection = _Connection(parsed.hostname, parsed.port, timeout=30)
        self.token = token
        self.sequence = secrets.randbelow(0xfffffffe) + 1
        self._burst_size = None

    def close(self):
        self.connection.close()

    def _packet(self, op, path, offset=0, count=0, data=b'', *, frame_size=FRAME_SIZE):
        path = os.fsencode(path)
        if (not path or b'\0' in path or len(path) > DATA_SIZE
                or HEADER.size + len(path) + len(data) > frame_size
                or (op == READ and not 0 < count <= frame_size - HEADER.size)):
            raise ValueError('路径或数据超出单帧容量')
        self.sequence = self.sequence % 0xffffffff + 1
        return HEADER.pack(MAGIC, 1, op, self.sequence, 0, offset, count, len(path)) + path + data

    def _request(self, endpoint, packet, limit):
        try:
            headers = {'Authorization': 'Bearer ' + self.token}
            if packet is not None:
                headers['Content-Type'] = 'application/octet-stream'
            self.connection.request('GET' if packet is None else 'POST', endpoint, packet, headers)
            response = self.connection.getresponse()
            body = response.read(limit + 1)
        except (OSError, http.client.HTTPException) as error:
            self.close()
            raise RuntimeError(f'文件回复中断（{type(error).__name__}: {error}），操作结果可能未知，未自动重试') from None
        if response.status != 200:
            self.close()
            raise RuntimeError(f'HTTP {response.status}: {body.decode(errors="replace")}；操作结果可能未知，未自动重试')
        if len(body) > limit:
            self.close()
            raise RuntimeError('文件回复超过容量')
        return body

    def benchmark(self, data):
        if not 1 <= len(data) <= 256 * 1024:
            raise ValueError('直收样本长度应为 1..262144 字节')
        reply = json.loads(self._request('/v1/benchmark', data, 128))
        if reply != {'bytes': len(data), 'crc32': zlib.crc32(data)}:
            raise RuntimeError('C3 直收长度或 CRC32 不匹配')

    @property
    def burst_size(self):
        if self._burst_size is None:
            capabilities = json.loads(self._request('/v1/capabilities', None, 4096))
            size = capabilities.get('files_burst_size') if isinstance(capabilities, dict) else None
            if type(size) is not int or not FRAME_SIZE <= size <= 0xffff:
                raise ValueError('设备公布的文件批量帧长度无效')
            self._burst_size = min(size, MAX_BURST_FRAME)
        return self._burst_size

    def _decode(self, packet, body, frame_size=FRAME_SIZE):
        _, _, op, request_id, _, offset, count, path_length = HEADER.unpack_from(packet)
        path = packet[HEADER.size:HEADER.size + path_length]
        if not HEADER.size <= len(body) <= frame_size:
            raise RuntimeError('文件回复长度错误')
        magic, version, operation, sequence, error, next_offset, amount, path_size = HEADER.unpack_from(body)
        if (magic, version, operation, sequence, path_size) != (MAGIC, 1, op, request_id, 0):
            raise RuntimeError('文件回复与请求不匹配')
        if error:
            raise OSError(error, os.strerror(error), os.fsdecode(path))
        payload = body[HEADER.size:]
        if op in (STAT, READ, LIST, DEVINFO) and amount != len(payload):
            raise RuntimeError('文件回复数据量不符')
        if op not in (STAT, READ, LIST, DEVINFO) and payload:
            raise RuntimeError('文件回复包含意外数据')
        if op == READ and (amount > count or next_offset != offset + amount):
            raise RuntimeError('读取偏移或长度不符')
        if op == WRITE and (amount != count or next_offset != offset + amount):
            raise RuntimeError('写入未完整完成')
        return payload, next_offset, amount

    def call(self, op, path, offset=0, count=0, data=b''):
        packet = self._packet(op, path, offset, count, data)
        return self._decode(packet, self._request('/v1/files', packet, FRAME_SIZE))

    def batch(self, requests):
        if not 1 <= len(requests) <= 16:
            raise ValueError('每批需要 1..16 个请求')
        if requests[0][0] not in (READ, WRITE) or any(r[0] != requests[0][0] for r in requests):
            raise ValueError('每批只接受同一种 read 或 write 操作')
        burst_size = self.burst_size
        packets = [self._packet(*request, frame_size=burst_size) for request in requests]
        read = requests[0][0] == READ
        frame_size = burst_size if read and any(r[3] > DATA_SIZE for r in requests) else FRAME_SIZE
        body = struct.pack('<' + 'H' * (len(packets) + 1), len(packets),
                           *(len(packet) for packet in packets)) + b''.join(packets)
        if read and len(body) > 4096:
            raise ValueError('读取请求头超过 4096 字节')
        body = self._request('/v1/files/batch', body, len(packets) * ((frame_size if read else HEADER.size) + 2))
        results, position = [], 0
        try:
            for packet in packets:
                if len(body) - position < 2:
                    raise RuntimeError('批量回复缺失，操作结果可能未知，未自动重试')
                length, = struct.unpack_from('<H', body, position)
                position += 2
                if not length:
                    raise RuntimeError('批量操作结果可能未知，未自动重试')
                if length > frame_size or length > len(body) - position:
                    raise RuntimeError('批量回复长度错误')
                results.append(self._decode(packet, body[position:position + length], frame_size))
                position += length
            if position != len(body):
                raise RuntimeError('批量回复包含额外记录')
        except (OSError, RuntimeError):
            self.close()
            raise
        return results

    def stat(self, path):
        data, _, _ = self.call(STAT, path)
        if len(data) != 20:
            raise RuntimeError('stat 回复长度错误')
        size, mtime, mode = struct.unpack('<QQI', data)
        return dict(size=size, mtime=mtime, mode=oct(mode))

    def list(self, path):
        offset = 0
        while True:
            data, next_offset, _ = self.call(LIST, path, offset, DATA_SIZE)
            if not data:
                return
            if next_offset <= offset:
                raise RuntimeError('目录分页没有前进')
            position = 0
            while position < len(data):
                if position + 2 > len(data):
                    raise RuntimeError('目录记录被截断')
                length, = struct.unpack_from('<H', data, position)
                position += 2
                if not length or position + length > len(data):
                    raise RuntimeError('目录名称长度错误')
                yield os.fsdecode(data[position:position + length])
                position += length
            offset = next_offset

    def put(self, local, remote):
        name = os.fsencode(remote)
        if not name or name.endswith(b'/') or b'\0' in name:
            raise ValueError('需要完整的远端文件名')
        if b'/' not in name:
            name = b'./' + name
        stage = name[:name.rindex(b'/') + 1] + b'.epass-upload-' + secrets.token_hex(8).encode()
        if len(stage) + len(name) > DATA_SIZE:
            raise ValueError('目标和暂存路径合计过长，无法安全提交')
        chunk_size = self.burst_size - HEADER.size - len(stage)
        if chunk_size <= 0:
            raise ValueError('路径过长，无法写入数据')
        created = False
        try:
            with open(local, 'rb') as source:
                initial = os.fstat(source.fileno())
                if not stat.S_ISREG(initial.st_mode):
                    raise ValueError('上传源必须是普通文件')
                self.call(CREATE_EXCL, stage)
                created = True
                offset = 0
                while offset < initial.st_size:
                    requests, position = [], offset
                    for _ in range(16):
                        size = min(chunk_size, initial.st_size - position)
                        if not size:
                            break
                        data = source.read(size)
                        if len(data) != size:
                            raise RuntimeError('上传期间本机文件长度改变')
                        requests.append((WRITE, stage, position, size, data))
                        position += size
                    self.batch(requests)  # _decode checks every write offset and byte count.
                    offset = position
                final = os.fstat(source.fileno())
                if (final.st_size, final.st_mtime_ns) != (initial.st_size, initial.st_mtime_ns):
                    raise RuntimeError('上传期间本机文件已改变')
            if self.stat(stage)['size'] != offset:
                raise RuntimeError('远端暂存文件长度不符')
            self.call(RENAME, stage, count=len(name), data=name)
            created = False
            return offset
        finally:
            if created:
                try:
                    self.call(REMOVE, stage)
                except (OSError, RuntimeError, http.client.HTTPException):
                    # A lost rename reply may mean this handle was already consumed.
                    # Never remove the destination or retry the commit.
                    pass

    def get(self, remote, local):
        info = self.stat(remote)
        offset, size = 0, info['size']
        chunk_size = self.burst_size - HEADER.size
        request_size = HEADER.size + len(os.fsencode(remote))
        batch_size = min(16, 4094 // (request_size + 2))
        if not batch_size:
            raise ValueError('路径过长，无法读取数据')
        destination = Path(local)
        try:
            previous = destination.lstat()
        except FileNotFoundError:
            previous = None
        if previous and not stat.S_ISREG(previous.st_mode):
            raise ValueError('本机下载目标必须是普通文件')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.epass-get-',
                                             delete=False) as target:
                temporary = Path(target.name)
                while offset < size:
                    requests, position = [], offset
                    for _ in range(batch_size):
                        count = min(chunk_size, size - position)
                        if not count:
                            break
                        requests.append((READ, remote, position, count))
                        position += count
                    for request, (data, offset, amount) in zip(requests, self.batch(requests), strict=True):
                        if amount != request[3] or len(data) != amount:
                            raise RuntimeError('下载期间文件长度改变')
                        if target.write(data) != amount:
                            raise OSError('本机下载文件写入不完整')
                if self.stat(remote) != info:
                    raise RuntimeError('下载期间远端文件已改变')
                target.flush()
                if previous:
                    os.fchmod(target.fileno(), previous.st_mode & 0o777)
                os.fsync(target.fileno())
            temporary.replace(destination)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return offset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--token', default=os.environ.get('EPASS_WIFI_TOKEN'))
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('stat', 'ls', 'mkdir', 'rm'):
        commands.add_parser(name).add_argument('path')
    for name, fields in (('put', ('local', 'remote')), ('get', ('remote', 'local')), ('mv', ('path', 'target'))):
        command = commands.add_parser(name)
        for field in fields:
            command.add_argument(field)
    truncate = commands.add_parser('truncate')
    truncate.add_argument('path')
    truncate.add_argument('size', type=int)
    args = parser.parse_args()
    if not args.token:
        parser.error('需要 --token 或 EPASS_WIFI_TOKEN')
    client = Client(args.url, args.token)
    try:
        if args.command == 'stat':
            print(json.dumps(client.stat(args.path), ensure_ascii=False))
        elif args.command == 'ls':
            for name in client.list(args.path):
                print(name)
        elif args.command == 'put':
            print(f'已上传 {client.put(args.local, args.remote)} 字节')
        elif args.command == 'get':
            print(f'已下载 {client.get(args.remote, args.local)} 字节')
        elif args.command == 'mv':
            target = os.fsencode(args.target)
            client.call(RENAME, args.path, count=len(target), data=target)
        elif args.command == 'truncate':
            client.call(TRUNCATE, args.path, args.size)
        else:
            client.call({'mkdir': MKDIR, 'rm': REMOVE}[args.command], args.path)
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
        parser.exit(1, f'{error}\n')
    finally:
        client.close()


if __name__ == '__main__':
    main()
