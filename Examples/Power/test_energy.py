"""Synthetic arithmetic and rejection checks. No hardware or recorded power data."""
import csv
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from energy import integrate

HERE = Path(__file__).resolve().parent
HEADER = "time_us,voltage_v,current_ma\n"


def read(samples, gap=2000, count=2):
    return integrate(StringIO(HEADER + samples), max_gap_us=gap, confirmed_effects=count)


def command(path):
    return subprocess.run([sys.executable, "-B", str(HERE / "energy.py"), str(path),
                           "--max-gap-us", "2000", "--confirmed-effects", "2"],
                          capture_output=True, text=True, timeout=10)


class Energy(unittest.TestCase):
    def test_synthetic_cli_irregular_intervals_and_changing_voltage(self):
        process = command(HERE / "synthetic.csv")
        self.assertEqual(process.returncode, 0, process.stderr)
        # 4 -> 12 mW for 1 ms, then 12 -> 8 mW for 2 ms.
        self.assertEqual(json.loads(process.stdout), {
            "samples": 3, "duration_us": 3000, "largest_gap_us": 2000, "energy_mj": 0.028,
            "sampled_peak_current_ma": 4, "confirmed_effects": 2, "mj_per_confirmed_effect": 0.014,
        })

    def test_no_confirmations_preserves_total(self):
        result = read("123,3,4\n1000123,3,4\n", gap=1_000_000, count=0)
        self.assertEqual(result["confirmed_effects"], 0)
        self.assertEqual(result["energy_mj"], 12)
        self.assertIsNone(result["mj_per_confirmed_effect"])

    def test_zero_current_is_a_measurement(self):
        result = read("9007199254740992,3,0\n9007199254740993,3,0\n", gap=1)
        self.assertEqual(result["duration_us"], 1)
        self.assertEqual(result["mj_per_confirmed_effect"], 0)

    def test_incomplete_or_invalid_series(self):
        for samples in ("", "1,2,3\n", "1,2,3\n\n3,2,3\n", "1,2,3\n2,3,\n", "1,2,3\n2,3\n",
                        "1,2,3\n2,3,5,6\n", "1,2,3\n1,2,3\n", "2,2,3\n1,2,3\n",
                        "1,2,3\n2002,2,3\n", "1,2,3\n2.1,2,3\n", "-1,2,3\n0,2,3\n",
                        '1,2,3\n2,3,"4\n', "0,2,3\n2,1e308,1e308\n"):
            with self.subTest(samples=samples), self.assertRaises((ValueError, csv.Error)):
                read(samples)

    def test_invalid_values(self):
        for value in ("", "nan", "Inf", "-inf", "invalid", "-0.1"):
            for pair in (f"{value},1", f"1,{value}"):
                with self.subTest(pair=pair), self.assertRaises(ValueError):
                    read(f"0,1,2\n10,{pair}\n")
        with self.assertRaises(ValueError):
            read("0,0,3\n1,1,3\n")

    def test_parameters_and_header(self):
        for gap, count in ((0, 1), (-1, 1), (2, -1), (2, 1.2)):
            with self.assertRaises(ValueError):
                read("0,1,2\n1,1,2\n", gap, count)
        with self.assertRaises(ValueError):
            integrate(["time_ms,voltage_v,current_ma"], max_gap_us=1, confirmed_effects=1)

    def test_cli_refuses_partial_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "interrupted.csv"
            path.write_text(HEADER + "0,2,2\n1000,3,4\n3001,4,2\n")
            result = command(path)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("gap of 2001 us", result.stderr)


if __name__ == "__main__":
    unittest.main()
