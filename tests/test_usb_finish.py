from pathlib import Path
import subprocess
import tempfile
import unittest


class UsbFinishTest(unittest.TestCase):
    def test_uart_fragmentation(self):
        source = r'''
#include <assert.h>
#include "bmc_usb_finish.h"
int main(void) {
    const uint8_t frame[] = "\002EPASS-DFU-DONE\003";
    const uint8_t next[] = "\002EPASS-DFU-NEXT\003";
    const unsigned length = sizeof(frame) - 1;
    for (unsigned split = 0; split < sizeof(next) - 1; ++split) {
        unsigned m = 0;
        assert(!bmc_usb_next_rx(&m, next, split));
        assert(bmc_usb_next_rx(&m, next + split, sizeof(next) - 1 - split));
        assert(!bmc_usb_finish_rx(&m, next, sizeof(next) - 1));
        assert(!bmc_usb_next_rx(&m, frame, length));
    }
    for (unsigned split = 0; split < length; ++split) {
        unsigned match = 0;
        assert(!bmc_usb_finish_rx(&match, frame, split));
        assert(bmc_usb_finish_rx(&match, frame + split, length - split));
        assert(!match);
    }
    unsigned match = 0;
    assert(!bmc_usb_finish_rx(&match, frame + 1, length - 1));
    assert(!bmc_usb_finish_rx(&match, frame, length - 1));
    assert(!bmc_usb_finish_rx(&match, (const uint8_t *)"?", 1));
    assert(!bmc_usb_finish_rx(&match, frame, 1));
    assert(bmc_usb_finish_rx(&match, frame, length));
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "check"
            include = Path(__file__).resolve().parents[1] / "main"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I", include, "-x", "c", "-", "-o", binary],
                           input=source, text=True, check=True)
            subprocess.run([binary], check=True)

    def test_defer_maintenance_until_ota_idle(self):
        include = Path(__file__).resolve().parents[1] / "main"
        debug = (include / "bmc_debug.c").read_text()
        flags = debug[debug.index("    unsigned finish_match ="):debug.index("    for (;;) {", debug.index("static void debug_task("))]
        poll = debug[debug.index("        if (n > 0) {", debug.index("static void debug_task(")):
                     debug.index("#ifdef EPASS_DISPLAY_RESCUE", debug.index("static void debug_task("))]
        source = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "bmc_usb_finish.h"
typedef int esp_err_t;
static bool fel_default, in_fel, self_ota_active, pending, committed, sleep_preparing, locked;
static int saves, boots;
#define append(...) ((void)0)
#define spl_nand_is_fel() in_fel
#define xSemaphoreTake(...) (!locked)
#define pdTRUE 1
#define app_ota_pending() pending
#define bmc_ota_committed() committed
#define ESP_LOGI(tag, fmt, msg) ((void)(msg))
#define esp_err_to_name(err) (err)
#define persist_mode(fel) (fel_default = (fel), ++saves)
#define run_command(owner, cmd, out, ...) (assert(!fel_default), (void)(out), ++boots)
''' + flags + r'''
static void consume(const uint8_t *bytes, int n) {
''' + poll + r'''
    }
}
int main(void) {
    static const uint8_t frames[] = "\002EPASS-DFU-NEXT\003\002EPASS-DFU-DONE\003";
    bool *busy[] = { &self_ota_active, &pending, &committed };
    for (unsigned i = 0; i < sizeof(busy) / sizeof(*busy); ++i) {
        fel_default = in_fel = locked = true;
        saves = boots = 0;
        consume(frames, 6);
        consume(frames + 6, sizeof(frames) - 7);
        assert(next_requested && finish_requested && !saves && !boots);
        locked = false;
        *busy[i] = true;
        consume(NULL, 0);
        assert(next_requested && finish_requested && !saves && !boots);
        consume(frames, sizeof(frames) - 1);
        *busy[i] = false;
        consume(NULL, 0);
        consume(NULL, 0);
        assert(!next_requested && !finish_requested && saves == 1 && boots == 1);
        printf("busy=%u NEXT=%d DONE=%d\n", i, saves, boots);
    }
    for (int sleep = 0; sleep <= 1; ++sleep) {
        pending = fel_default = true;
        consume(frames, sizeof(frames) - 1);
        assert(next_requested && finish_requested);
        sleep_preparing = sleep;
        in_fel = sleep;
        consume(NULL, 0);
        sleep_preparing = pending = false;
        in_fel = true;
        consume(NULL, 0);
        assert(!next_requested && !finish_requested && saves == 1 && boots == 1);
    }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "defer"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                            "-I", include, "-x", "c", "-", "-o", binary],
                           input=source, text=True, check=True)
            subprocess.run([binary], check=True)
