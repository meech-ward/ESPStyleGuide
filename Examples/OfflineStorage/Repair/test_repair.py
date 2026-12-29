"""Model a clock error, recovery, one HTTP refusal and a later link interruption."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check import verify
from repair import bench, exercise

A, B, ELF = "a" * 16, "b" * 16, "c" * 64
COST = "us=400 stack=2500"
RESET = "rst:0x15 (USB_UART_HPSYS),boot:0x1e"


def start(boot, depth):
    return [RESET, f"ROOM boot={boot} storage=0 station=0 elf={ELF}",
            f"STORE ready depth={depth} capacity=3969", "TIME READY", "TIME OK",
            f"WIFI READY target=esp32c6 app=room_monitor elf={ELF}", "WIFI ip=192.0.2.2",
            "ROOM HTTP status=0 port=80", "WIFI source=ok"]


def save(boot, seq, depth):
    return [f"ROOM seq={seq} ms={seq*5000} ppm=500 temp_mc=21000 rh_milli=50000 "
            "rev=1 limit=1000 streak=0 archive=queued stack=4000 minimum=100000",
            f"STORE saved boot={boot} seq={seq} depth={depth} {COST}"]


def fixture():
    old, new = start(A, 0), start(B, 4)
    old += save(A, 1, 1) + ["ARCHIVE open tls=0 flags=1", f"SEND boot={A} seq=1 result=certificate {COST}"]
    for seq in range(2, 5):
        old += save(A, seq, seq)
    new += [f"SEND boot={A} seq=1 result=refused {COST}"]
    for seq in range(1, 13):
        new += save(B, seq, seq + 4)
    new += [f"RETRY boot={A} seq=1 waited_us=60000012"]
    server = []
    data = ["boot,sequence,time_ms,ppm,temp_mc,rh_milli"]
    for boot, count in [(A, 4), (B, 26)]:
        for seq in range(1, count + 1):
            if boot == B and seq > 12:
                new += save(B, seq, 1)
            depth = 16 - seq if boot == A else max(0, 12 - seq)
            key = f"boot={boot} seq={seq}"
            new.extend([f"SEND {key} result=ack {COST}", f"STORE released {key} depth={depth} {COST}"])
            if boot == B and seq == 20:
                new.extend(["WIFI drop=ESP_OK", "WIFI disconnected reason=8", "WIFI ip=192.0.2.2"])
            server.append(f"ARCHIVE {key} effect=stored")
            data.append(f"{boot},{seq},{5000*seq},500,21000,50000")
    return old, new, server, data


class Repair(unittest.TestCase):
    def test_clock_changes_only_on_c6(self):
        old, new, _, _ = fixture()
        output, device = StringIO(), BytesIO()
        args = SimpleNamespace(elf=ELF, receiver="192.0.2.9", ssid="room")
        with patch.object(bench, "usb_reset"), patch.object(bench, "time") as clock, \
                patch.object(bench, "serial_lines", side_effect=[old, new]), redirect_stdout(output):
            clock.time.return_value = 1800000000
            exercise(args, BytesIO(b"test-only\n"), device)
        commands = device.getvalue().splitlines()
        self.assertEqual([line for line in commands if b"CLOCK" in line],
                         [b"CLOCK 1802764800", b"CLOCK 1800000000"])
        self.assertEqual(commands.count(b"DROP"), 1)
        self.assertNotIn("test-only", output.getvalue())
        self.assertEqual(output.getvalue().count("ROOM boot="), 2)

    def test_replay(self):
        old, new, server, data = fixture()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, rows in zip(("01.txt", "02.txt", "server.txt", "readings.csv"), (old, new, server, data)):
                lines = [line.replace("WIFI ip=192.0.2.2", "WIFI lease") for line in rows
                         if line != RESET and line != "TIME READY" and not line.startswith("WIFI READY")]
                (folder / name).write_text("\n".join(lines) + "\n")
            result = verify(folder)
            self.assertEqual(result["saved_while_held"], 12)
            self.assertEqual(result["delivery"]["readings"], 30)
            second = folder / "02.txt"
            text = second.read_text()
            for before, after in [("60000012", "112"), ("result=refused", "result=busy"),
                                  ("WIFI drop=ESP_OK\n", "")]:
                second.write_text(text.replace(before, after))
                with self.assertRaises(ValueError):
                    verify(folder)


if __name__ == "__main__":
    unittest.main()
