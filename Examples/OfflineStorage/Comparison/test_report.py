"""Change observations before comparing checksums to exercise the USB parser."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import report


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.images = json.loads((report.RESULTS / "images.json").read_text())
        cls.logs = {p.stem: p.read_text() for p in report.RESULTS.glob("*.txt")}

    def test_recorded(self):
        runs = report.compare()
        for name, restored, append, ack, worst_append, worst_ack in [
                ("ram", 0, 2.06, 1.75, 37, 15),
                ("littlefs", 3840, 56557.44, 10277.26, 1192667, 1400622),
                ("flash", 3969, 1130.90, 878.52, 60563, 10169)]:
            row = runs[name]
            self.assertEqual(row["restored"], restored)
            self.assertEqual(round(row["mean_append_us"], 2), append)
            self.assertEqual(round(row["mean_ack_us"], 2), ack)
            self.assertEqual(row["worst_append_us"], worst_append)
            self.assertEqual(row["worst_ack_us"], worst_ack)

    def test_updated_set_and_mixed_runs(self):
        current = report.compare(report.RETEST)
        self.assertEqual(current["flash"]["start"]["erases"], 0)
        self.assertEqual(current["flash"]["restored"], 3969)
        self.assertEqual(current["littlefs"]["restored"], 3840)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for filename in report.UPDATED:
                (folder / filename).write_bytes((report.RETEST / filename).read_bytes())
            self.assertEqual(report.compare(folder, recorded=True), current)
            # The RAM image is unchanged. An older capture also parses, but
            # pairing it with the new flash images misstates what we ran.
            (folder / "ram.txt").write_bytes((report.RESULTS / "ram.txt").read_bytes())
            report.compare(folder)
            with self.assertRaisesRegex(ValueError, "recorded ram.txt changed"):
                report.compare(folder, recorded=True)

    def test_first_sector_erase_is_image_specific(self):
        original = self.images["flash"]
        newer = dict(original, elf="e" * 64)
        historical = self.logs["flash"]
        current = historical.replace(original["elf"], newer["elf"])
        clean = current.replace("bytes=12 erases=1", "bytes=12 erases=0")
        report.verify("flash", newer, clean)
        with self.assertRaises(ValueError):
            report.verify("flash", newer, current)
        with self.assertRaises(ValueError):
            report.verify("flash", original, clean.replace(newer["elf"], original["elf"]))

    def test_every_row_required(self):
        for name, log in self.logs.items():
            rows = log.splitlines()
            for i in range(len(rows)):
                with self.subTest(store=name, removed=i), self.assertRaises(ValueError):
                    report.verify(name, self.images[name], "\n".join(rows[:i] + rows[i + 1:]))

    def test_identity(self):
        for name, log in self.logs.items():
            image = self.images[name]
            changes = [(image["elf"], "1" * 64), ("sample=40", "sample=48"),
                       ("END PASS", "END FAIL"), ("PHASE steady", "PHASE full")]
            for old, new in changes:
                with self.subTest(store=name, change=old), self.assertRaises(ValueError):
                    report.verify(name, image, log.replace(old, new, 1))
        for offset in ("0x0", "0x8000", "0x10000"):
            changed = json.loads(json.dumps(self.images))
            changed["flash"]["images"][offset] = changed["ram"]["images"][offset]
            if offset != "0x10000":
                changed["flash"]["images"][offset] = [16, "1" * 64]
            with self.subTest(partition=offset), self.assertRaises(ValueError):
                report.check_images(changed)

    def test_phase_and_restart(self):
        for name, old, new in [
                ("ram", "depth=0 us=4", "depth=128 us=4"),
                ("ram", "bytes=0 erases=0", "bytes=0 erases=1"),
                ("littlefs", "depth=3840 us=", "depth=0 us="),
                ("littlefs", "acks=3840", "acks=3839"),
                ("littlefs", "sum_us=28957407", "sum_us=260361"),
                ("littlefs", "wall_us=36839968", "wall_us=1000"),
                ("littlefs", "erases=486", "erases=0"),
                ("flash", "writes=3970", "writes=3969"),
                ("flash", "ack_max=424", "ack_max=425"),
                ("flash", "erases=63", "erases=62"),
                ("flash", "PHASE drain depth=0", "PHASE drain depth=1")]:
            self.assertIn(old, self.logs[name])
            with self.subTest(store=name, change=old), self.assertRaises(ValueError):
                report.verify(name, self.images[name], self.logs[name].replace(old, new, 1))

    def test_c6_budget_and_scan(self):
        for name, old, new, reason in [
                ("flash", "object=48", "object=45786", "object size"),
                ("flash", "heap=469800", "heap=999999999", "internal RAM"),
                ("flash", "task_us=780316", "task_us=999999999", "task time"),
                ("flash", "us=280711", "us=1", "scan time"),
                ("littlefs", "us=173099", "us=1", "scan time"),
                ("littlefs", "us=1290500", "us=1", "scan time")]:
            self.assertIn(old, self.logs[name])
            with self.subTest(change=old), self.assertRaisesRegex(ValueError, reason):
                report.verify(name, self.images[name], self.logs[name].replace(old, new))

    def test_filesystem_work(self):
        log = self.logs["littlefs"]
        for old, new, reason in [
                ("sum_us=28957407", "sum_us=260362", "timings"),
                ("bytes=992400", "bytes=24576", "filesystem writes"),
                ("erases=486", "erases=476", "filesystem erases"),
                ("bytes=7622736", "bytes=16", "filesystem writes"),
                ("erases=3647", "erases=3599", "filesystem erases"),
                ("bytes=150624", "bytes=16", "filesystem writes")]:
            self.assertIn(old, log)
            with self.subTest(change=old), self.assertRaisesRegex(ValueError, reason):
                report.verify("littlefs", self.images["littlefs"], log.replace(old, new))
        fast = log.replace("sum_us=28957407 max_us=260362", "sum_us=512 max_us=1")
        fast = fast.replace("ack_us=5261959 ack_max=192584", "ack_us=512 ack_max=1")
        with self.assertRaisesRegex(ValueError, "flash traffic"):
            report.verify("littlefs", self.images["littlefs"], fast)

    def test_copied_peak_needs_the_recorded_digest(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for filename in report.CHECKSUM:
                (folder / filename).write_bytes((report.RESULTS / filename).read_bytes())
            recorded = report.compare(folder, recorded=True)
            for name, old, new in [("flash", "max_us=60563", "max_us=1403"),
                                   ("littlefs", "max_us=1192667", "max_us=69403"),
                                   ("littlefs", "ack_max=1400622", "ack_max=20258")]:
                with self.subTest(change=old):
                    path = folder / (name + ".txt")
                    path.write_text(self.logs[name].replace(old, new))
                    self.assertNotEqual(report.compare(folder), recorded)
                    with self.assertRaisesRegex(ValueError, "recorded .* changed"):
                        report.compare(folder, recorded=True)
                    path.write_text(self.logs[name])


if __name__ == "__main__":
    unittest.main()
