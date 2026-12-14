from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("cc"), "host C compiler unavailable")
class BleSecHostTests(unittest.TestCase):
    def test_ble_sec_protocol_and_crypto(self):
        tests = Path(__file__).resolve().parent
        main = tests.parent / "main"
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "ble_sec_host"
            subprocess.run(
                [
                    "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    str(tests / "ble_sec_host.c"),
                    str(main / "ble_sec.c"),
                    str(main / "ble_crypto.c"),
                    "-lcrypto",
                    "-o", str(binary),
                ],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
