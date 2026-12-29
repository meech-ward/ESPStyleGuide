"""Replay the archived S3 results. CA startup stops before provisioning. US exercises pairing and recovery."""
import json
from pathlib import Path
import re
import unittest

from replay import check

RESULTS = Path(__file__).with_name("results")
IMAGES = json.loads((RESULTS / "images.json").read_bytes())


def capture(name):
    text = (RESULTS / name).read_bytes().decode("ascii")
    if not text.endswith("\n") or "\r" in text:
        raise ValueError(f"Incomplete or unexpected line ending in {name}")
    return text


class Evidence(unittest.TestCase):
    def test_bus(self):
        for board in ("sense", "plus"):
            for n in range(1, 4):
                with self.subTest(board=board, trial=n):
                    self.assertEqual(check(capture(f"{board}-{n}.txt")), ("0x00000306", 5414))

    def test_country_not_in_board_file(self):
        self.assertEqual(IMAGES["radio"]["regions"], "AU EU IN JP KR NZ SG US".split())
        for board, role in (("sense", "station"), ("plus", "ap")):
            elf = IMAGES[board]["link"]["elf"]
            for n in range(1, 4):
                with self.subTest(board=board, trial=n):
                    rows = capture(f"{board}-ca-{n}.txt").splitlines()
                    self.assertEqual(len(rows), 9)
                    self.assertEqual(rows[0], f"LINK boot role={role} elf={elf}")
                    self.assertEqual(rows[1], "LINK country=CA channels=48")
                    for row in rows[2:5]:
                        self.assertRegex(row, r"^E +\d+ ev morse_bcf_load_mbin\[542\] Possible malformed "
                                              r"BCF file\. Unable to find regdom section for 'CA'$")
                    stamps = [int(row.split()[1]) for row in rows[2:6]]
                    self.assertTrue(0 < stamps[0] < stamps[1] < stamps[2] <= stamps[3])
                    self.assertRegex(rows[5], r"^E +\d+ ev mmdrv_init\[255\] Firmware init failed$")
                    self.assertRegex(rows[6], r"^E \(\d+\) Morse Micro HaLow NetIF: mmwlan_boot failed "
                                              r"- 1, transceiver is not usable$")
                    self.assertEqual(rows[7:], ["LINK mmhalow_init=-1", "LINK stopped boot=-1 provisioned=0"])

    def test_us_boot_and_invalid_usb(self):
        us = json.loads((RESULTS / "us/images.json").read_bytes())
        self.assertEqual(us["radio"], IMAGES["radio"])
        for board, role in (("sense", "station"), ("plus", "ap")):
            with self.subTest(board=board):
                image = us[board]
                self.assertEqual(image["role"], role)
                self.assertEqual(image["flash_mb"], IMAGES[board]["flash_mb"])
                identity = f"role={role} elf={image['elf']}"
                ready = f"WIFI READY {identity}"
                boot = [f"LINK boot {identity}", "LINK country=US channels=48",
                        "LINK chip=0x00000306 fw=2.1.1 lib=2.14.3",
                        "LINK initialized country=US channels=25,27,26 max_dbm=5 provisioned=0"]
                self.assertEqual(capture(f"us/{board}-boot.txt").splitlines(), boot + [ready] * 4)
                expected = boot + [ready]
                for case in ("overlength", "incomplete", "nul"):
                    expected.extend([f"TEST send={case}", ready])
                expected.extend(["TEST send=empty", "LINK stopped enable=-1"])
                expected.extend(boot + [ready, ready, "TEST done"])
                self.assertEqual(capture(f"us/{board}-usb.txt").splitlines(), expected)

    def test_ap_failure_and_rebuild(self):
        before = json.loads((RESULTS / "us/images.json").read_bytes())
        after = json.loads((RESULTS / "link/images.json").read_bytes())
        self.assertEqual(before["sense"], after["sense"])
        self.assertEqual(before["radio"], after["radio"])
        self.assertEqual(before["plus"]["diram"], after["plus"]["diram"])
        self.assertEqual(after["plus"]["app_bytes"] - before["plus"]["app_bytes"], 16)
        rows = capture("link/crash.txt").splitlines()
        events = [row.split(" ", 1)[1] for row in rows]
        for board in ("sense", "plus"):
            info = before[board]
            boot = f"{info['role']} LINK boot role={info['role']} elf={info['elf']}"
            self.assertEqual(events.count(boot), 2)
        self.assertEqual([row.split()[1] for row in events[18:24]],
                         ["WIFI", "UDP", "Guru", "PC", "EXCVADDR:", "Backtrace:"])
        self.assertTrue(events[19].startswith("station UDP START "))
        self.assertIn("LoadProhibited", events[20])
        self.assertTrue(events[21].startswith("ap PC      : 0x42092747 "))
        self.assertTrue(events[22].startswith("ap EXCVADDR: 0x00000018 "))
        self.assertEqual(events[24:26], ["station RESET", "ap RESET"])
        self.assertEqual(events[-1], "test idle")

    def test_local(self):
        for board in ("sense", "plus"):
            with self.subTest(board=board):
                it = iter(capture(f"{board}-local.txt").splitlines())
                self.assertEqual(next(it), "LOCAL boot elf=" + IMAGES[board]["udp_local"]["elf"])
                for trial in range(1, 4):
                    self.check_round(it)
                    self.assertRegex(next(it), rf"^LOCAL ok pass={trial} elapsed_us=\d+ stack_free_min=6828$")
                self.assertEqual(list(it), ["LOCAL done"])

    def check_round(self, it):
        # The device rejects four invalid inputs before sending anything.
        for count, timeout in [(20, 750), (20, 750), (0, 750), (1, 0)]:
            self.assertEqual(next(it), f"UDP START run=1 count={count} timeout_ms={timeout} gap_ms=100")
            self.assertEqual(next(it), "UDP END run=1 sent=0 matched=0 lost=0 ignored=0 errors=1 error=22")
        self.check_burst(it, 16909060, 400, 0, [0, 6, 1, 0, 1], {2, 5})
        self.check_burst(it, 16909060, 150, 0, [5], {1})
        self.assertEqual(next(it), "UDP READY")
        self.assertEqual(next(it), "UDP ECHO run=16909060 seq=1")
        self.check_burst(it, 4275878552, 150, 10, [0, 0, 0], set(), echo=True)
        self.assertEqual(next(it), "UDP READY")

    def check_burst(self, it, run, timeout, gap, ignored, losses, echo=False):
        count = len(ignored)
        self.assertEqual(next(it), f"UDP START run={run} count={count} timeout_ms={timeout} gap_ms={gap}")
        for seq, dropped in enumerate(ignored, 1):
            if echo:
                self.assertEqual(next(it), f"UDP ECHO run={run} seq={seq}")
            state = "timeout" if seq in losses else "ok"
            row = next(it)
            match = re.fullmatch(rf"UDP REPLY run={run} seq={seq} state={state} elapsed_us=(\d+) "
                                 rf"ignored={dropped} error=0", row)
            self.assertIsNotNone(match, row)
            self.assertEqual(int(match[1]) >= timeout * 1000, seq in losses)
        self.assertEqual(next(it), f"UDP END run={run} sent={count} matched={count - len(losses)} "
                                   f"lost={len(losses)} ignored={sum(ignored)} errors=0 error=0")


if __name__ == "__main__":
    unittest.main()
