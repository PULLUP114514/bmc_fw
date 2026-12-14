from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("cc"), "host C compiler unavailable")
class BmcTimeTests(unittest.TestCase):
    def test_automatic_policy_and_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            headers = {
                "esp_err.h": """#pragma once
typedef int esp_err_t;
enum { ESP_OK, ESP_FAIL, ESP_ERR_INVALID_ARG };
const char *esp_err_to_name(esp_err_t);
""",
                "esp_attr.h": "#define RTC_NOINIT_ATTR\n",
                "esp_random.h": "uint32_t esp_random(void);\n",
                "esp_system.h": """typedef enum { ESP_RST_UNKNOWN, ESP_RST_POWERON,
    ESP_RST_BROWNOUT, ESP_RST_DEEPSLEEP, ESP_RST_PWR_GLITCH } esp_reset_reason_t;
esp_reset_reason_t esp_reset_reason(void);
""",
                "nvs.h": """typedef int nvs_handle_t;
enum { NVS_READONLY, NVS_READWRITE };
enum { ESP_ERR_NVS_NOT_FOUND = 0x1102 };
esp_err_t nvs_open(const char *, int, nvs_handle_t *);
esp_err_t nvs_get_u8(nvs_handle_t, const char *, uint8_t *);
esp_err_t nvs_set_u8(nvs_handle_t, const char *, uint8_t);
esp_err_t nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);
""",
            }
            for name, contents in headers.items():
                (root / name).write_text(contents)
            binary = root / "bmc_time"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", directory,
                            str(Path(__file__).with_name("bmc_time_host.c")), "-o", str(binary)], check=True)
            subprocess.run([binary], check=True)
