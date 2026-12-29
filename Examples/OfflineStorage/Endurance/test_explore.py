"""Exercise a synthetic offline page in a fresh temporary directory."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import explore
from test_trial import fixture
import trends
import trial


class Explore(unittest.TestCase):
    def test_page_from_verified_evidence(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            run = trial.pack(folder, folder / "trial.zip")
            heap = trends.summarize((folder / "01.txt").read_text().splitlines(), run["monitor"])
            (folder / "expected.json").write_text(json.dumps(run))
            (folder / "trends.json").write_text(json.dumps(heap))

            html = explore.page(folder)
            self.assertEqual(html.count("<details>"), 6)
            self.assertEqual(html.count('viewBox="0 0 240 120"'), 2)
            self.assertIn("8,641</b>Unique Pi records", html)
            self.assertIn("1–3, 14–132, 4334–4452, 8639–8641", html)
            self.assertIn("595–605 s", html)
            self.assertIn("0–5 s", html)
            self.assertIn("54 matched", html)
            self.assertIn("Missing replies</dt><dd>4", html)
            self.assertIn("-600 B", html)
            for private in ["000000000000000a", "ppm=", "ROOM boot=", str(folder)]:
                self.assertNotIn(private, html)
            self.assertNotRegex(html, r"<script|https?://|<link|src=")

            heap["pairs"][0]["lower"] += 1
            (folder / "trends.json").write_text(json.dumps(heap))
            with self.assertRaisesRegex(ValueError, "trends.json"):
                explore.page(folder)

    def test_operations_in_usb_order(self):
        def op(action, seq, depth):
            return f"STORE {action} boot=000000000000000a seq={seq} depth={depth} us=400 stack=3000"

        event = {"after_seq": 3, "first_empty_release": 6}
        lines = ["WIFI lease", op("released", 3, 0), op("saved", 4, 1), op("saved", 5, 2),
                 "WIFI lease", op("released", 4, 1), op("saved", 6, 2), op("released", 5, 1),
                 op("released", 6, 0), op("saved", 7, 1)]
        self.assertEqual(explore.trace(lines, event), ([0, 1, 2, 1, 2, 1, 0], 2))
        with self.assertRaisesRegex(ValueError, "missing final"):
            explore.trace(lines[:-2], event)

    def test_brackets_and_unmatched_minutes(self):
        self.assertEqual(explore.bounds([1024, 8320]), "1–9 s")
        self.assertEqual(explore.bounds([0, 5000]), "0–5 s")
        missing = explore.comparison(trends.pair(1, {10: 120}, {11: 120}), "", 1)
        self.assertIn("No match", missing)
        self.assertNotIn("0 B", missing)
        increased = explore.comparison(trends.pair(1, {1: 10, 2: 12}, {1: 10, 2: 13}), "", 1)
        self.assertIn("+0.5 B", increased)
        self.assertIn('class="increase" style="width:25.000%"', increased)
        unchanged = explore.comparison(trends.pair(1, {1: 10}, {1: 10}), "", 1)
        self.assertIn("0 B", unchanged)


if __name__ == "__main__":
    unittest.main()
