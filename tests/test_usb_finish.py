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
