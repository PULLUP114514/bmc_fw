import ctypes
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest


class BleReadFilesTest(unittest.TestCase):
    def test_encrypted_file_operations(self):
        header = Path(__file__).resolve().parents[1] / "main"
        with tempfile.TemporaryDirectory() as directory:
            so = Path(directory) / "gate.so"
            subprocess.run(["cc", "-shared", "-fPIC", "-I", str(header), "-x", "c", "-", "-o", str(so)],
                           input='#include "ble_files.h"\nint gate(void *f, size_t n, unsigned id) {return ble_file_request(f,n,id);}',
                           text=True, check=True)
            gate = ctypes.CDLL(str(so)).gate
            gate.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint32]
            def allowed(op, path=b"/", count=0, offset=0, extra=b"", device_id=7):
                frm = struct.pack("<IHHIIQII", 0x31534645, 1, op, 7, 0, offset, count, len(path)) + path + extra
                return bool(gate(frm, len(frm), device_id))
            for op in (1, 2, 4, 9, 10, 12, 13, 14):
                self.assertTrue(allowed(op, count=119 if op in (2, 4) else 0))
            for op in (3, 6, 7, 8, 11, 15, 16, 255):
                self.assertFalse(allowed(op))
            folder = "/sd/相册/冬天 01".encode()
            for path in (b"/photos", b"/root/.config", folder, b"/" + b"dir/" * 478 + b"abc"):
                self.assertTrue(allowed(5, path), path)
            for path in (b"/", b"relative", b"/root/", b"//a", b"/a//b", b"/.", b"/..",
                         b"/root/./a", b"/sd/../a", b"/a/   ", b"/a\\b", b"/a\x00b", b"/x\ny",
                         b"/a\x7f", b"/" + b"dir/" * 478 + b"abcd"):
                self.assertFalse(allowed(5, path), path)
            self.assertFalse(allowed(5, folder, offset=1))
            self.assertFalse(allowed(5, folder, offset=2**32))
            self.assertFalse(allowed(5, folder, count=1))
            self.assertFalse(allowed(5, folder, extra=b"x"))
            self.assertFalse(allowed(5, folder, count=1, extra=b"x"))
            self.assertFalse(allowed(5, folder, device_id=8))
            for op in (3, 6, 7, 8, 11):
                self.assertFalse(allowed(op, folder))
            self.assertFalse(allowed(10, b"/dispimg"))
            self.assertFalse(allowed(10, offset=1))
            self.assertTrue(allowed(2, b"/assets/" + b"a" * 500, 1916, 2**40))
            self.assertFalse(allowed(2, count=1917))
            self.assertFalse(allowed(2, count=1, extra=b"x"))
            self.assertFalse(allowed(1, b"a"))
            self.assertFalse(allowed(1, b"/a\x00b"))
            self.assertFalse(allowed(14, b"/random"))
            self.assertFalse(allowed(9, offset=1))
            self.assertFalse(allowed(4, count=1, device_id=8))
            staging = b"/assets/.epass-upload-abcdef01"
            self.assertTrue(allowed(19))
            self.assertTrue(allowed(19, count=2, extra=b"\x01\x00"))
            self.assertFalse(allowed(19, count=1, extra=b"\x01"))
            self.assertTrue(allowed(11, staging))
            self.assertTrue(allowed(3, staging, 1, 65535, b"x"))
            self.assertFalse(allowed(3, staging, 1, 65536, b"x"))
            self.assertFalse(allowed(3, b"/other", 1, 0, b"x"))
            self.assertTrue(allowed(6, staging))
            self.assertTrue(allowed(6, b"/root/.epass/wifi.conf"))
            self.assertTrue(allowed(6, b"/dispimg/card-01.jpg"))
            self.assertFalse(allowed(6, b"/dispimg"))
            self.assertFalse(allowed(6, b"/dispimg/"))
            self.assertFalse(allowed(6, b"/dispimg/.hidden.jpg"))
            self.assertFalse(allowed(6, b"/dispimg/.."))
            self.assertFalse(allowed(6, b"/dispimg/sub/card.jpg"))
            self.assertFalse(allowed(6, b"/dispimg/card.jpg", offset=1))
            self.assertFalse(allowed(6, b"/dispimg/card.jpg", count=1, extra=b"x"))
            self.assertFalse(allowed(6, b"/root/.epass/epass_cfg.bin"))
            destination = "/assets/相片.jpg".encode()
            self.assertTrue(allowed(20, staging, len(destination), extra=destination))
            for dest in (b"", b"/assets/..", b"/assets/.", b"/other/a", b"/assets/a/b",
                         b"/assets/\x00", b"/assets/.epass-upload-9", staging):
                self.assertFalse(allowed(20, staging, len(dest), extra=dest))
            self.assertFalse(allowed(20, staging, 2, extra=destination))
            for op in (21, 22):
                self.assertTrue(allowed(op, staging))
                self.assertFalse(allowed(op, staging, 9, extra=b"/assets/a"))
            for op in (20, 21, 22):
                data = destination if op == 20 else b""
                for path in (b"/assets/a", b"/assets/../.epass-upload-1", b"/.epass-upload-z"):
                    self.assertFalse(allowed(op, path, len(data), extra=data))
                self.assertFalse(allowed(op, staging, len(data), 1, data))
                self.assertFalse(allowed(op, staging, len(data), 2**32, data))
                self.assertFalse(allowed(op, staging, len(data), extra=data, device_id=8))
            self.assertTrue(allowed(7, staging, 9, extra=b"/assets/a"))
            self.assertFalse(allowed(7, staging, 9, extra=b"/others/a"))
            self.assertFalse(allowed(7, staging, 11, extra=b"/assets/a/b"))


if __name__ == "__main__":
    unittest.main()
