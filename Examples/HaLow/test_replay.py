"""Synthetic vendor output only. No measured values or hardware captures."""

import unittest

from replay import check


SYNTHETIC = """MM-IoT-SDK Porting Assistant
----------------------------

Memory allocation                    [ PASS ]
Memory reallocation                  [ PASS ]
Passage of time                      [ PASS ]
Task creation and preemption         [ PASS ]
WLAN HAL initialisation
Hard reset device
SDIO/SPI Startup                     [ PASS ]
Read chip id from the MM chip        [ PASS ]

Detected mm6108 chip ID 0x00000206
Verify BUSY pin                      [ SKIP ]
CONFIG_HALOW_PS_MODE disabled. Skipping BUSY pin.
Bulk write/read into the MM chip     [ PASS ]
Raw throughput test                  [ PASS ]

Note: This will not be the final WLAN TPUT. See test step for more info.
    Time spent (ms):   2501
    Transaction count: 1000
    Bytes xferred:     2992000
    Raw TPUT (kbit/s): 9570

Validate MM firmware                 [ PASS ]
Validate BCF                         [ PASS ]

13 total test steps. 10 passed, 0 failed, 2 no result, 1 skipped
"""


class SyntheticReport(unittest.TestCase):
    def test_profiles(self):
        for chip in ("0x00000206", "0x00000306", "0x00000406"):
            report = SYNTHETIC.replace("0x00000206", chip)
            self.assertEqual(check(report), (chip, 9570))
            colored = report.replace("PASS", "\x1b[32mPASS\x1b[0m").replace("\n", "\r\n")
            self.assertEqual(check(colored), (chip, 9570))

    def test_missing_or_duplicated_lines(self):
        lines = SYNTHETIC.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.strip():
                with self.subTest(line=line):
                    self.assertRaises(ValueError, check, "".join(lines[:i] + lines[i + 1:]))
                    self.assertRaises(ValueError, check, "".join(lines[:i] + [line] + lines[i:]))

    def test_contradictions(self):
        for before, after in [
            ("PASS", "FAIL"), ("SKIP", "PASS"), ("mm6108", "mm8108"),
            ("0x00000206", "0x00000609"), ("2501", "1200"), ("1000", "0"),
            ("2992000", "2992001"), ("9570", "9571"), ("0 failed", "1 failed"),
            ("Hard reset device", "Hard reset device\nESP-ROM:esp32s3"),
        ]:
            with self.subTest(before=before):
                self.assertRaises(ValueError, check, SYNTHETIC.replace(before, after, 1))
        at_boundary = SYNTHETIC.replace("2501", "2500").replace("9570", "9574")
        for report in (at_boundary, SYNTHETIC[:-1], SYNTHETIC * 2, SYNTHETIC + "reset\n"):
            self.assertRaises(ValueError, check, report)


if __name__ == "__main__":
    unittest.main()
