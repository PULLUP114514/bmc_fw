"""Exercise actual wake init, main's restart decision and the bootloader RTC branches."""
from pathlib import Path
import subprocess
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
MAIN = TESTS.parent / "main"


class BootHostTests(unittest.TestCase):
    def test_wake_and_retry(self):
        debug = (MAIN / "bmc_debug.c").read_text()
        runtime = (MAIN / "bmc_runtime.c").read_text()
        main = (MAIN / "epass_bmc.c").read_text()
        recovery = (MAIN / "bmc_recovery.c").read_text()
        hook = (MAIN.parent / "bootloader_components/bmc_rescue/hooks.c").read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "boot_under_test.h").write_text(
                recovery[recovery.index("void bmc_recovery_mark_app_ready("):
                         recovery.index("void bmc_recovery_request_rescue(")] +
                hook[hook.index("void bootloader_after_init("):] +
                debug[debug.index("void bmc_debug_watch_boot("):
                      debug.index("bool bmc_debug_prepare_sleep(")] +
                runtime[runtime.index("static enum bmc_button_action poll_key_boot("):
                        runtime.index("void bmc_runtime_poll(")] +
                "static void poll_ready(bool app_ready) {\n" +
                debug[debug.index("                if (app_ready || BmcRuntimeChargePending()"):
                      debug.index("                ble_sec_set_runtime_flags(rescue_mode, app_ready)")] +
                "}\n" +
                debug[debug.index("esp_err_t bmc_debug_init("):] +
                "static int start_app(bmc_boot_t boot) {\n" +
                main[main.index("    esp_err_t debug_err ="):main.index("#elif CONFIG_BMC_SPL_NAND")] +
                "return debug_err;\n}\n")
            binary = root / "boot"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                            "-I", str(root), "-I", str(MAIN), str(TESTS / "bmc_boot_host.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([binary], check=True)


if __name__ == "__main__":
    unittest.main()
