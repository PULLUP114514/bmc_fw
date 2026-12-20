from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("cc"), "host C compiler unavailable")
class StreetPassRadioTests(unittest.TestCase):
    def test_gap_failures_and_retry(self):
        tests = Path(__file__).resolve().parent
        source = (tests.parent / "main/ble_debug.c").read_text()
        state = source[source.index("static bmc_pass_rf_tier_t applied_pass_adv_tier"):
                       source.index("static volatile bool pocket_synced;")]
        poll = source[source.index("static int configure_pass_tx("):
                      source.index("static void pocket_on_sync(")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pass_poll_under_test.h").write_text(state + poll)
            binary = root / "pass_rf"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I", str(root), str(tests / "bmc_pass_rf_host.c"),
                            "-lz", "-o", str(binary)], check=True)
            lines = subprocess.check_output([str(binary)], text=True).splitlines()

        for line in lines[:-1]:
            tier, tx, rx, tx_error, rx_error, payload = line.split(" ", 5)
            status = json.loads(payload)
            target = ("off", "L1", "L2", "L3")[int(tier)]
            self.assertEqual(status["rf_target"], target)
            self.assertIs(status["rf_adv"], bool(int(tx)))
            self.assertIs(status["rf_scan"], bool(int(rx)))
            self.assertEqual(status["rf_adv_err"], int(tx_error))
            self.assertEqual(status["rf_scan_err"], int(rx_error))
            partial = int(tx_error) or int(rx_error)
            self.assertEqual(status["rf"], "partial" if partial else target)
            self.assertTrue(status["enabled"] and status["configured"] and status["confirmed"])
            self.assertEqual(status["peer_id"], "0000000000000001")
        short = json.loads(lines[-1].removeprefix("short "))
        self.assertEqual(short["rf"], "partial")
        self.assertIn("unread", short)
        self.assertNotIn("rf_target", short)
