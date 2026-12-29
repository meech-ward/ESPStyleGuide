"""Synthetic bursts with known costs, connection boundaries and a lost receipt."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from report import report

ELF = "a" * 64
BOOT = "01abcdeffedcba98"


def fixture(lose_at=None):
    monitor = [f"WIFI READY target=esp32c6 app=burst elf={ELF}", f"BURST boot={BOOT} groups=16 size=12"]
    server = ["READY port=8443"]
    readings = ["boot,sequence,time_ms,ppm,temp_mc,rh_milli"]
    session = 0
    for seq in range(1, 193):
        reuse = 12 < (seq - 1) % 48 + 1 <= 36
        mode = "reuse" if reuse else "fresh"
        readings.append(f"{BOOT},{seq},{seq * 5000},{seq + 400},21000,42000")
        for attempt in (1, 2):
            new = not reuse or seq % 12 == 1 or attempt == 2
            if new:
                session += 1
                index = 0
            index += 1
            key = f"boot={BOOT} seq={seq}"
            server.append(f"SESSION id={session} index={index} {key}")
            server.append(f"ARCHIVE {key} effect={'stored' if attempt == 1 else 'repeat'}")
            lost = seq == lose_at and attempt == 1
            us = 1500 if lost else 500 if new else 20
            keep = reuse and seq % 12 and not lost
            monitor.append(f"PUT seq={seq} attempt={attempt} mode={mode} carried={int(not new)} "
                           f"connects={int(new)} kept={int(keep)} result={'transport' if lost else 'ack'} "
                           f"us={us} heap={80000 if keep else 90000} low={70000 - seq} stack={6000 - seq}")
            if not lost:
                break
            server.append("ARCHIVE no_reply_after_commit")
    return {"monitor.txt": monitor + ["BURST PASS"], "server.txt": server, "readings.csv": readings}


class Burst(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, data):
        for name, lines in data.items():
            (self.folder / name).write_text("\n".join(lines) + "\n")

    def test_balanced_costs(self):
        self.write(fixture())
        result = report(self.folder, ELF)
        fresh, reuse = result["fresh"], result["reuse"]
        self.assertEqual(result["receiver"], dict(sessions=104, stored=192, repeats=0, recovery=None))
        self.assertEqual((fresh["connects"], reuse["connects"]), (96, 8))
        self.assertIsNone(fresh["established_ack_us"])
        self.assertEqual(reuse["established_ack_us"]["n"], 88)
        self.assertEqual(reuse["new_ack_us"]["n"], 8)
        self.assertEqual(reuse["reading_us"], dict(n=96, min=20, median=20, p95=500, max=500))
        self.assertEqual((fresh["total_request_us"], reuse["total_request_us"]), (48000, 5760))
        self.assertEqual(result["paired_reuse_minus_fresh"]["total_request_us"]["median"], -10560)
        self.assertEqual((result["minimum_internal_heap_bytes"], result["minimum_main_stack_bytes"]), (69808, 5808))
        self.assertEqual(reuse["internal_heap_when_kept_bytes"]["max"], 80000)
        self.assertEqual(len(result["cycles"]), 4)
        for cycle in result["cycles"]:
            self.assertEqual([b["mode"] for b in cycle["blocks"]], ["fresh", "reuse", "reuse", "fresh"])
            self.assertEqual([b["readings"] for b in cycle["blocks"]], [12] * 4)
            self.assertEqual(cycle["reuse_minus_fresh"]["median_reading_us"], -480)

    def test_retry_charged_to_same_reading(self):
        self.write(fixture(15))
        result = report(self.folder, ELF, 15)
        server, reuse = result["receiver"], result["reuse"]
        self.assertEqual((server["sessions"], server["stored"], server["repeats"]), (105, 192, 1))
        self.assertEqual(server["recovery"], dict(seq=15, mode="reuse", stored_session=13, stored_index=3,
                                                 failed_us=1500, scheduled_backoff_ms=500,
                                                 repeat_session=14, repeat_ack_us=500))
        self.assertEqual((reuse["attempts"], reuse["readings"], reuse["connects"]), (97, 96, 9))
        self.assertEqual(reuse["established_ack_us"]["n"], 87)
        self.assertEqual(reuse["reading_us"]["max"], 2000)
        self.assertEqual(reuse["total_request_us"], 5760 - 20 + 1500 + 500)
        self.assertEqual(result["cycles"][0]["reuse_minus_fresh"]["total_request_us"], -8580)
        self.assertEqual(result["cycles"][1]["reuse_minus_fresh"]["total_request_us"], -10560)
        for wrong in (None, 0, 14, 193):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                report(self.folder, ELF, wrong)

    def test_drop_at_boundaries(self):
        for seq in (1, 12, 13, 24, 25, 36, 37, 192):
            with self.subTest(seq=seq):
                self.write(fixture(seq))
                result = report(self.folder, ELF, seq)
                self.assertEqual(result["receiver"]["sessions"], 105)
                self.assertEqual(result["receiver"]["recovery"]["seq"], seq)

    def test_contradictions(self):
        for name, changes in {
            "monitor.txt": [("elf=a", "elf=f"), (BOOT, "0" * 16), ("groups=16", "groups=12"),
                            ("seq=2 ", "seq=1 "), ("mode=reuse", "mode=fresh"), ("attempt=2", "attempt=1"),
                            ("carried=1", "carried=0"), ("connects=0", "connects=1"), ("kept=1", "kept=0"),
                            ("kept=0 result=transport", "kept=1 result=transport"), ("transport", "ack"),
                            ("transport", "bad_reply"), ("ack ", "retired "), ("ack ", "bad_reply "),
                            ("us=500", "us=0"), ("heap=90000", "heap=100"), ("low=69998", "low=70000"),
                            ("stack=5998", "stack=6000"), ("PASS", "FAIL")],
            "server.txt": [("8443", "8444"), ("id=2 ", "id=1 "), ("index=3", "index=4"),
                           ("index=12", "index=1"), ("id=14 index=1", "id=13 index=4"),
                           (BOOT, "0" * 16), ("seq=15 ", "seq=16 "), ("repeat", "stored"),
                           ("stored", "repeat"), ("stored", "conflict"), ("no_reply_after_commit", "late")],
            "readings.csv": [("sequence", "seq"), (BOOT, "0" * 16), (",2,10000", ",1,10000"),
                             ("5000,", "5001,"), ("401,", "400,"), ("21000", "21001"), ("42000", "42001")]
        }.items():
            data = fixture(15)
            self.write(data)
            original = (self.folder / name).read_text()
            for old, new in changes:
                with self.subTest(name=name, old=old, new=new):
                    self.assertIn(old, original)
                    (self.folder / name).write_text(original.replace(old, new, 1))
                    with self.assertRaises(ValueError):
                        report(self.folder, ELF, 15)

    def test_missing_duplicate_or_reordered_rows(self):
        data = fixture(15)
        for name, rows in data.items():
            for changed in (rows[:-1], rows[:5] + rows[6:], rows[:5] + rows[4:],
                            rows[:5] + rows[5:7][::-1] + rows[7:], rows + [""]):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.write({**data, name: changed})
                    report(self.folder, ELF, 15)

    def test_cli_binds_raw_capture_even_if_costs_are_unchanged(self):
        self.write(fixture(15))
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("report.py")), str(self.folder),
               "--elf", ELF, "--lose-at", "15"]
        expected = self.folder / "expected.json"
        expected.write_bytes(subprocess.check_output(cmd))
        self.assertEqual(json.loads(expected.read_text())["boot"], BOOT)
        cmd += ["--check", str(expected)]
        subprocess.check_output(cmd)
        csv = self.folder / "readings.csv"
        csv.write_bytes(csv.read_bytes().replace(b"\n", b"\r\n"))
        check = subprocess.run(cmd, capture_output=True)
        self.assertNotEqual(check.returncode, 0)
        self.assertIn(b"report or raw capture changed", check.stderr)


if __name__ == "__main__":
    unittest.main()
