"""Synthetic frames generated on a little-endian host by nicho810/XIAO-PowerBread v3.0.0."""
import csv
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from energy import integrate
from powerbread import ACK, START, STOP, capture, convert, inspect


# Firmware/XPB-Firmware-PlatformIO/lib/xpb_protocol/xpb_protocol.cpp
# xpb_build_config_frame (ohms) and xpb_build_realtime_frame (volts, ms).
CONFIG = bytes.fromhex("aa55fe090ad7a33ccdcc4c3d0168")  # 0.020, 0.050
FIRST = bytes.fromhex("aa5501143333534052499d3a0000a0406f12033b64000000d1")  # 3.3, .0012, 5, .002, 100
SECOND = bytes.fromhex("aa5501143333534052499d3a0000a0406f12033b6e000000ca")  # same values at 110
LAST = bytes.fromhex("aa550114cdcc4c4017b7d13a9a9999400ad7a33b7800000071")  # 3.2, .0016, 4.8, .005, 120
TRACE = CONFIG + FIRST + SECOND + LAST


def decode(raw=TRACE, *, channel="A", shunt=20, gap=10000):
    return convert(raw, channel=channel, shunt_mohm=shunt, max_gap_us=gap)


class PowerBread(unittest.TestCase):
    def test_inspect_before_choosing_a_load(self):
        report = inspect(TRACE)
        self.assertEqual(report["frames"], 3)
        self.assertEqual(report["largest_gap_ms"], 10)
        self.assertEqual(report["duration_ms"], 20)
        self.assertEqual(report["A"]["configured_mohm"], 20)
        self.assertEqual(report["B"]["configured_mohm"], 50)
        self.assertAlmostEqual(report["B"]["shunt_uv"][1], 5000, delta=0.001)
        with self.assertRaises(ValueError):
            inspect(CONFIG + FIRST + FIRST)

    def test_commands(self):
        # xpb_build_frame with zero payload.
        self.assertEqual([cmd.hex() for cmd in (START, ACK, STOP)],
                         ["aa55c000aa", "aa55c1005e", "aa55c20073"])

    def test_both_channels_keep_repeated_values_and_meter_time(self):
        for channel, shunt, volts, ma, mj in (
            ("A", 20, [3.3, 3.3, 3.2], [60, 60, 80], 4.25),
            ("B", 50, [5, 5, 4.8], [40, 40, 100], 5.40),
        ):
            with self.subTest(channel=channel):
                output = decode(channel=channel, shunt=shunt)
                rows = list(csv.DictReader(StringIO(output)))
                self.assertEqual([int(row["time_us"]) for row in rows], [100000, 110000, 120000])
                for row, voltage, current in zip(rows, volts, ma):
                    self.assertAlmostEqual(float(row["voltage_v"]), voltage, delta=1e-6)
                    self.assertAlmostEqual(float(row["current_ma"]), current, delta=1e-5)
                report = integrate(StringIO(output), max_gap_us=10000, confirmed_effects=2)
                self.assertAlmostEqual(report["energy_mj"], mj, delta=1e-6)

    def test_reject_single_bit_errors_in_config_and_data(self):
        for index in range(len(TRACE)):
            with self.subTest(index=index), self.assertRaises(ValueError):
                decode(TRACE[:index] + bytes([TRACE[index] ^ 1]) + TRACE[index + 1:])

    def test_reject_partial_or_discontinuous_input(self):
        for raw in (TRACE[:-1], TRACE + b"\xaa", TRACE + CONFIG, FIRST + SECOND,
                    CONFIG + FIRST, CONFIG + FIRST + FIRST, CONFIG + SECOND + FIRST,
                    CONFIG + FIRST + LAST):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode(raw)

    def test_channel_and_capture_settings(self):
        for options in (dict(channel="C"), dict(shunt=50), dict(channel="B", shunt=20), dict(gap=9999)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                decode(**options)

    def test_load_only_checks_apply_to_selected_channel(self):
        # Same inputs as LAST except negative shunt voltage or zero bus voltage on A.
        for field, expected, last in (
            ("shunt_uv", -1600, "aa550114cdcc4c4017b7d1ba9a9999400ad7a33b7800000094"),
            ("bus_v", 0, "aa5501140000000017b7d13a9a9999400ad7a33b78000000c8"),
        ):
            raw = CONFIG + FIRST + SECOND + bytes.fromhex(last)
            with self.subTest(last=last), self.assertRaises(ValueError):
                decode(raw)
            self.assertAlmostEqual(inspect(raw)["A"][field][0], expected, delta=0.001)
            decode(raw, channel="B", shunt=50)


class Meter:
    def __init__(self, data):
        self.read = BytesIO(data).read
        self.sent = []

    def write(self, command):
        self.sent.append(command)
        return len(command)


class Capture(unittest.TestCase):
    def test_idle_text_and_bounded_run(self):
        meter = Meter(b"V0:3.3,I0:60.0\n" + TRACE + LAST)
        self.assertEqual(capture(meter, 3), TRACE)
        self.assertEqual(meter.sent, [START, ACK, STOP])

    def test_repeated_config_before_data(self):
        for repeats in (1, 2):
            meter = Meter(CONFIG * repeats + TRACE)
            self.assertEqual(capture(meter, 3), TRACE)
            self.assertEqual(meter.sent, [START] + [ACK] * (1 + repeats) + [STOP])

    def test_mismatched_excess_or_late_config(self):
        other = bytes.fromhex("aa55fe09cdcc4c3dcdcc4c3d0182")  # Both 50 mΩ on the bench.
        for data in (other + TRACE, CONFIG[:-1] + b"\0" + TRACE, CONFIG * 3 + TRACE,
                     CONFIG + FIRST + CONFIG + SECOND + LAST):
            meter = Meter(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                capture(meter, 3)
            self.assertEqual(meter.sent[-1], STOP)

    def test_abandoned_handshake_retries_once_without_extending_startup(self):
        meter = Meter(b"x" + TRACE)
        with patch("powerbread.time.monotonic", side_effect=[0, 0] + [1.6] * 20):
            self.assertEqual(capture(meter, 3), TRACE)
        self.assertEqual(meter.sent, [START, START, ACK, STOP])

        meter = Meter(b"")
        with patch("powerbread.time.monotonic", side_effect=[0, 1.59, 1.6, 2.9, 3]):
            with self.assertRaises(TimeoutError):
                capture(meter, 3)
        self.assertEqual(meter.sent, [START, START, STOP])

    def test_complete_idle_line_after_abandoned_config(self):
        table = b"A: 4.92V 0.00mV 0.00mA 0.00mW | B: 3.30V -40.00mV -0.80mA -2.64mW\n"
        short = b"V0:4.92,I0:0.00,P0:0.00,V1:3.30,I1:-0.80,P1:-2.64\n"
        for line in (table, short):
            meter = Meter(CONFIG + line + TRACE)
            self.assertEqual(capture(meter, 3), TRACE)
            self.assertEqual(meter.sent, [START, ACK, START, ACK, STOP])

        for raw in (CONFIG + table[:10] + TRACE, CONFIG + b"A: invalid\n" + TRACE,
                    CONFIG + table + CONFIG + table + TRACE, CONFIG + FIRST + table + TRACE):
            meter = Meter(raw)
            with self.subTest(raw=raw), self.assertRaises((TimeoutError, ValueError)):
                capture(meter, 3)
            self.assertEqual(meter.sent[-1], STOP)
            self.assertLessEqual(meter.sent.count(START), 2)

    def test_stale_samples_before_config_do_not_enter_the_new_trace(self):
        meter = Meter(LAST[11:] + LAST + TRACE)
        self.assertEqual(capture(meter, 3), TRACE)
        self.assertEqual(meter.sent, [START, ACK, STOP])

    def test_no_config_and_bad_config(self):
        meter = Meter(b"")
        with patch("powerbread.time.monotonic", side_effect=[0, 1, 3]):
            with self.assertRaises(TimeoutError):
                capture(meter, 3)
        self.assertEqual(meter.sent, [START, STOP])
        meter = Meter(CONFIG[:-1] + b"\0")
        with self.assertRaises(ValueError):
            capture(meter, 3)
        self.assertEqual(meter.sent, [START, STOP])

    def test_no_resync_after_ack_and_stop_on_failure(self):
        for raw in (TRACE[:-1], CONFIG + FIRST + b"x" + SECOND + LAST, TRACE[:-1] + b"\0"):
            meter = Meter(raw)
            with self.subTest(raw=raw), self.assertRaises((ValueError, TimeoutError)):
                capture(meter, 3)
            self.assertEqual(meter.sent, [START, ACK, STOP])

    def test_cli_checks_count_even_when_truncated_on_frame_boundary(self):
        tool = Path(__file__).with_name("powerbread.py")
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "meter.xpb"
            for data in (CONFIG + FIRST + SECOND, TRACE, TRACE + LAST):
                raw.write_bytes(data)
                result = subprocess.run([sys.executable, "-B", str(tool), "convert", str(raw),
                                         "--channel", "A", "--shunt-mohm", "20",
                                         "--max-gap-us", "10000", "--samples", "3"],
                                        capture_output=True, text=True, timeout=5)
                if data == TRACE:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, decode())
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("expected one configuration and 3 samples", result.stderr)
                    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
