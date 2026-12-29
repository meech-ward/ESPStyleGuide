"""Feed both console streams through the real driver without opening USB."""
from io import StringIO
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, call, patch

import recover
from recovery import report
from test_report import BOOT, capture, draw

IP = IPv4Address("192.168.10.1")


def sample(seq):
    return (f"ROOM seq={seq} ms={5000*seq} ppm=612 temp_mc=-1500 rh_milli=53000 rev=2 "
            "limit=1000 streak=0 archive=no_source stack=4200 minimum=200000")


def drive(masked=False, lease=IP):
    panel, monitor, output = MagicMock(), MagicMock(), StringIO()
    trace = capture(faults={15: "headers"} if masked else {3: "open", 15: "headers"})
    now, events = [0.0], []
    for n in range(1, 25):
        seq = 1 + (n-1)//4
        t = 1.125*n + 1.25*(n > 2) + 1.25*(n > 14)
        if n > 1 and n % 4 == 1:
            events.append((t-.2, monitor, sample(seq)))
        events.append((t, panel, trace[2*n-2]))
        state = "OFFLINE" if "offline" in trace[2*n-2] else "LIVE"
        events.append((t+.055, panel, draw(n, seq, state, (n-1) % 4)))
        if n in (2, 14):
            ack, down = "WIFI drop=ESP_OK", "WIFI disconnected reason=8 rssi=-61"
            events.append((t+.85, monitor, down if n == 2 else ack))
            events.append((t+.86, monitor, ack if n == 2 else down))
            events.append((t+(2 if n == 2 else 2.5), monitor, f"WIFI ip={lease}"))

    events.sort(key=lambda item: item[0])

    def select(ports, _, __, timeout):
        when, port, line = events[0]
        if now[0]+timeout < when:
            now[0] += timeout + .00001
            return [], [], []
        now[0] = when
        events.pop(0)
        port.read_until.return_value = (line+"\r\n").encode()
        return [port], [], []

    ok = "WIFI source=ok"
    idle = draw(0, 0, "SET SOURCE")
    with patch.object(recover.bench, "serial_lines", side_effect=[[ok, idle, idle], [sample(1)], [ok]]), \
            patch.object(recover, "select", select), patch.object(recover.time, "monotonic", lambda: now[0]):
        recover.capture(panel, monitor, IP, BOOT, output)
    return output.getvalue(), panel, monitor


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.log = Path(temp.name) / "capture.txt"

    def verify(self, text):
        self.log.write_text(text, encoding="ascii")
        return report(self.log)

    def test_dual_console_to_report(self):
        text, panel, monitor = drive()
        self.assertEqual(panel.write.call_args_list,
                         [call(b"\nSOURCE 0.0.0.0\n"), call(f"\nSOURCE {IP}\n".encode())])
        self.assertEqual(monitor.write.call_args_list, [call(b"\nDROP\n")]*2)
        self.assertNotIn(str(IP), text)
        result = self.verify(text)
        self.assertEqual(result["boot"], BOOT)
        self.assertEqual(result["other_errors"], [])
        self.assertEqual(result["fresh"]["cold_live"], 4)
        self.assertEqual(result["fresh"]["newer_live"], 5)
        self.assertEqual(result["reuse"]["cold_live"], 16)
        self.assertEqual(result["reuse"]["resumed_reuse"], 17)
        self.assertEqual(result["reuse"]["retained_seq"], 4)

    def test_missing_drop_or_unmatched_hardware_is_not_evidence(self):
        with self.assertRaisesRegex(ValueError, "inconclusive"):
            self.verify(drive(masked=True)[0])
        with self.assertRaisesRegex(SystemExit, "lease"):
            drive(lease=IPv4Address("192.168.10.2"))

    def test_matching_earlier_value_is_not_a_new_sample(self):
        text = drive()[0]
        # The recovered view can still carry the old sequence. It must
        # eventually show a new one within the same policy block.
        lines = text.splitlines()
        for n, row in enumerate(lines):
            if "DISPLAY " in row:
                poll = int(row.split("poll=")[1].split()[0])
                if 5 <= poll <= 12:
                    lines[n] = row.split()[0] + " " + draw(poll, 1, "LIVE", 4)
        with self.assertRaisesRegex(ValueError, "no later conversion"):
            self.verify("\n".join(lines))

    def test_new_connections_only_are_not_resumed_reuse(self):
        text = drive()[0]
        for row in capture(faults={3:"open", 15:"headers"})[30:48:2]:
            cold = row.replace("kept=1", "kept=0").replace("carried=1 connects=0", "carried=0 connects=1")
            text = text.replace(row, cold)
        with self.assertRaisesRegex(ValueError, "never resumed"):
            self.verify(text)

    def test_reject_missing_or_contradictory_rows(self):
        text = drive()[0]
        for old, new in [("START boot="+BOOT, "START boot=feedface00001111"), ("DROP after=2", "DROP after=1"),
                         ("WIFI lease", "WIFI lease extra"), ("WIFI drop=ESP_OK", "WIFI drop=ESP_FAIL"),
                         ("reason=8", "reason=3"), ("ROOM seq=3", "ROOM seq=4"),
                         ("ms=5000 ppm=612", "ms=5000 ppm=700"), ("n=15 mode=reuse", "n=15 mode=fresh"),
                         ("carried=1 connects=0", "carried=0 connects=1"),
                         ("OFFLINE seq=1", "LIVE seq=1"), ("END polls=24", "END polls=23")]:
            self.assertIn(old, text)
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.verify(text.replace(old, new, 1))
        lines = text.splitlines()
        for i, line in enumerate(lines):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.verify("\n".join(lines[:i]+lines[i+1:]))


if __name__ == "__main__":
    unittest.main()
