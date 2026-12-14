from pathlib import Path
import csv
import subprocess
import tempfile
import unittest


TESTS = Path(__file__).resolve().parent


def build_host(directory, source=TESTS.parent / "main/bat_gauge.c"):
    for name in ("esp_err.h", "esp_check.h", "esp_log.h"):
        header = directory / name
        if not header.exists():
            header.symlink_to(TESTS / "bq25601_stub.h")
    binary = directory / "gauge"
    (directory / "esp_timer.h").write_text("#include <stdint.h>\nint64_t esp_timer_get_time(void);\n")
    subprocess.run([
        "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
        "-I", str(directory), "-I", str(TESTS.parent / "main"),
        str(TESTS / "bat_gauge_host.c"), str(source), str(TESTS.parent / "main/bat_load.c"),
        "-o", str(binary),
    ], check=True)
    return binary


def discharge_replay(binary, samples):
    reply = subprocess.check_output([binary, "discharge-replay"],
                                    input="".join(f"{mv} {pwm}\n" for mv, pwm in samples),
                                    text=True)
    return [tuple(map(int, line.split())) for line in reply.splitlines()]


class BatteryGaugeTests(unittest.TestCase):
    def test_load_integration_and_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([build_host(Path(temp)), "runtime"], check=True)

    def test_charge_and_discharge_edges(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([build_host(Path(temp)), "edges"], check=True)

    def test_backlight_and_radio_learning(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([build_host(Path(temp)), "learning"], check=True)

    def test_discharge_endpoints_charge_transitions_and_sensor_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([build_host(Path(temp))], check=True)

    def test_brightness_changes_with_asynchronous_voltage_samples(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = build_host(Path(temp))
            for pct, light, heavy in ((25, 3548, 3516), (40, 3598, 3559), (50, 3626, 3600)):
                steps = [(light, 16)] * 30 + [(heavy, 255)] * 60 + [(light, 16)] * 60
                steps += [(heavy, 255), (light, 16)] * 40
                for offset in (-1, 0, 1):
                    with self.subTest(pct=pct, offset=offset):
                        samples = [(mv, steps[min(max(i + offset, 0), len(steps) - 1)][1])
                                   for i, (mv, _) in enumerate(steps)]
                        result = discharge_replay(binary, samples)
                        self.assertEqual([soc for soc, _ in result], [pct] * len(steps))
                        self.assertEqual(result[89][1], heavy)
                        self.assertEqual(result[149][1], light)

    def test_pwm_interpolation_startup_and_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = build_host(Path(temp))
            for pwm in (0, 4, 8, 16, 32, 64, 128, 196, 220, 255):
                mv = 3598 - round(39 * max(0, pwm - 16) / 239)
                self.assertEqual(discharge_replay(binary, [(mv, pwm)]), [(40, mv)])
            samples = [(3600, -1)] * 3 + [(3600, 255)] * 30
            samples += [(3600, -1)] * 60 + [(3600, 255)] * 90
            soc = [pct for pct, _ in discharge_replay(binary, samples)]
            self.assertEqual(soc[3:33], [50] * 30)
            self.assertEqual(soc[92], soc[0])
            self.assertEqual(soc[93], soc[92])
            self.assertEqual(soc[-1], 50)

    def test_persistent_voltage_drop_and_low_battery(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = build_host(Path(temp))
            samples = [(3626, 16)] + [(3598, 16)] * 120
            soc = [pct for pct, _ in discharge_replay(binary, samples)]
            self.assertEqual(soc[:11], [50] * 11)
            self.assertEqual(soc[-1], 40)
            for i in range(len(soc) - 10):
                self.assertIn(soc[i] - soc[i + 10], (0, 1))
            for pwm in (0, 16, 255, -1):
                low = discharge_replay(binary, [(3405, pwm)] + [(3300, pwm)] * 6)
                self.assertLessEqual(low[-1][0], 5)

    def test_recorded_charge_tail(self):
        trace = TESTS.parents[1] / "outputs/bmc-r05-charge-20261205.tsv"
        if not trace.is_file():
            self.skipTest("R0.5 board charge trace unavailable")
        with trace.open() as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        full = next(row for row in rows if row["status"] == "Full")
        segment = [row for row in rows if row["boot_id"] == full["boot_id"]
                   and row["voltage_uv"].isdigit()]
        samples = []
        for row in segment:
            seconds = int(float(row["uptime_s"]))
            limit = 1000 if seconds >= 27 else 500
            samples.append(f"{seconds} {int(row['voltage_uv']) // 1000} {limit} {int(row['status'] == 'Full')}")
        with tempfile.TemporaryDirectory() as temp:
            reply = subprocess.check_output([build_host(Path(temp)), "charge-replay"],
                                            input="\n".join(samples), text=True)
        results = [tuple(map(int, line.split())) for line in reply.splitlines()]
        end = segment.index(full)
        self.assertEqual(results[end - 1][0], 99)
        self.assertEqual(results[end], (100, 0))
        self.assertTrue(all(pct < 100 for pct, _ in results[:end]))
        for mv in (3900, 4100, 4200):
            k = next(k for k, row in enumerate(segment) if int(row["voltage_uv"]) >= mv * 1000)
            actual = float(full["uptime_s"]) - float(segment[k]["uptime_s"])
            self.assertLess(abs(results[k][1] - actual), 3 * 60)


if __name__ == "__main__":
    unittest.main()
