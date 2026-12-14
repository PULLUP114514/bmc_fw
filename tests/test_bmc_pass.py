from pathlib import Path
import base64
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def pack_streetpass_card(peer_id: int, name: str, bio: str,
                         palette_rgb565=None, pixels_2bpp: bytes = b"",
                         preset_id: int = 0) -> bytes:
    name_b = name.encode("utf-8")
    bio_b = bio.encode("utf-8")
    assert 1 <= len(name_b) <= 48
    if palette_rgb565 is not None:
        assert len(palette_rgb565) == 4 and len(pixels_2bpp) == 256
        assert len(bio_b) <= 153
        icon_kind = 1
        icon_b = struct.pack("<4H", *palette_rgb565) + pixels_2bpp
    else:
        assert len(bio_b) <= 240
        icon_kind = 0
        icon_b = struct.pack("<H", preset_id)

    raw_body = bytes([icon_kind, len(name_b), len(bio_b)]) + name_b + bio_b + icon_b
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)
    deflated = comp.compress(raw_body) + comp.flush()
    if len(deflated) < len(raw_body):
        flags = 0x02  # BMC_PASS_FLAG_DEFLATE
        body = deflated
    else:
        flags = 0x00
        body = raw_body
    header = bytes([0x02, flags]) + peer_id.to_bytes(8, "big") + body
    crc = crc16_ccitt(header)
    frame = header + struct.pack("<H", crc)
    assert 14 <= len(frame) <= 480
    return frame


@unittest.skipUnless(shutil.which("cc"), "host C compiler unavailable")
class BmcPassHostTests(unittest.TestCase):
    def test_bmc_pass_c_host_suite(self):
        tests = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "bmc_pass_host"
            subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                 str(tests / "bmc_pass_host.c"), "-lz", "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_deflate_adaptive_budget_for_full_chinese_4color_card(self):
        name = "罗德岛阿米娅兔兔博士十六字满名字"[:16]
        bio = ("官服求加好友Amiya1234舟Only场馆扩列集邮中欢迎拍肩互换通行证"
               "这是整整五十一个汉字的极限签名测试字串")[:51]
        self.assertEqual(len(name.encode("utf-8")), 48)
        self.assertLessEqual(len(bio.encode("utf-8")), 153)

        # Structured 32x32 4-color icon shrinks to a single BLE PDU (<238B)
        clean_pixels = bytes([(y // 8) * 0x55 for y in range(32) for _ in range(8)])
        clean_frame = pack_streetpass_card(
            0x123456789ABCDEF0, name, bio,
            palette_rgb565=(0x0000, 0xFFFF, 0x07E0, 0xF800),
            pixels_2bpp=clean_pixels,
        )
        self.assertTrue(clean_frame[1] & 0x02)
        self.assertLessEqual(len(clean_frame), 238)

        # Incompressible pseudo-random 256B bitmap automatically falls back to raw <= 480B
        noisy_pixels = zlib.compress(bytes(range(256)) * 3)[-256:]
        max_bio = "一" * 51
        noisy_frame = pack_streetpass_card(
            0x123456789ABCDEF0, "阿" * 16, max_bio,
            palette_rgb565=(0x0000, 0xFFFF, 0x07E0, 0xF800),
            pixels_2bpp=noisy_pixels,
        )
        self.assertLessEqual(len(noisy_frame), 480)
        b64 = base64.b64encode(noisy_frame).decode("ascii")
        pop_payload = json.dumps({"unread": 99, "items": [
            {"seq": 9999, "ts": 1770000000, "count": 99, "span_m": 120,
             "rssi": -55, "awake": 1, "b64": b64}
        ]})
        self.assertLess(len(pop_payload), 1024)


if __name__ == "__main__":
    unittest.main()
