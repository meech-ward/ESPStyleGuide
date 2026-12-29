"""Exercise timed USB control and replay without pySerial, a board or real sleeps."""
from collections import deque
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import capture
import report

ELF = "ab" * 32
CAUSE = "rst:0x15 (USB_UART_HPSYS),boot:0x1e (SPI_FAST_FLASH_BOOT)"
READY = f"CUT ready elf={ELF}"
STATES = ("before", "intent", "reclaim", "erased", "installed", "finished", "finished")


class Port:
    """Model the retained sector and answer only the expected command at each step."""
    def __init__(self):
        self.clock = 0
        self.queue = deque()
        self.pending = b""
        self.serial = 64
        self.turn = 0
        self.delays = []
        self.pulses = []
        self.idle = []
        self.command = "PRIME"
        self.boot = ["ESP-ROM:esp32c6", CAUSE, "I (84) app_main", READY]

    @property
    def in_waiting(self):
        return len(self.pending)

    def read(self, size):
        data, self.pending = self.pending[:size], self.pending[size:]
        return data

    def reset_input_buffer(self):
        self.queue.clear()
        self.pending = b""
        if self.turn:
            self.delays.append((self.clock - self.start) // 1000)

    def __setattr__(self, name, value):
        if name == "rts":
            if value:
                self.asserted = self.clock
            else:
                self.pulses.append((self.asserted, self.clock - self.asserted))
                self.queue.extend(self.boot)
        super().__setattr__(name, value)

    def read_until(self, *, size):
        if self.queue:
            self.last_read = self.clock
            return (self.queue.popleft() + "\r\n").encode()
        self.clock += 200_000_000_000
        return b""

    def write(self, data):
        if data != (self.command + "\n").encode() or self.queue:
            raise AssertionError("command out of order")
        if self.command == "GO":
            self.idle.append(self.clock - self.last_read)
        self.clock += 2_000_000  # The elapsed measurement must exclude write time.
        if self.command == "PRIME":
            self.queue.append("CUT primed serial=64 depth=63 repair_bytes=4")
            self.command = "GO"
        elif self.command == "GO":
            self.state = STATES[self.turn % len(STATES)]
            self.turn += 1
            self.command = f"CHECK {self.serial}"
            self.start = self.clock
        elif self.command.startswith("CHECK "):
            n = 64 if self.turn % len(STATES) == 0 else 63
            repair = 4 if self.state == "installed" else 0
            self.queue.append(f"CUT checked serial={self.serial} state={self.state} depth={n} verified={n} "
                              f"repair_bytes={repair} open_us={100000 + self.turn}")
            if self.state in ("installed", "finished"):
                self.serial += 1
            self.command = "STOP" if self.turn == 40 else "NEXT"
        elif self.command == "NEXT":
            self.serial += 1
            self.queue.append(f"CUT armed serial={self.serial} depth=63")
            self.command = "GO"
        else:
            self.queue.append("CUT done depth=0")
            self.command = None
        return len(data)


def drive(port):
    log = StringIO()

    def sleep(seconds):
        port.clock += round(seconds * 1_000_000_000)

    with patch.object(capture.time, "sleep", sleep), patch.object(capture.time, "monotonic_ns", lambda: port.clock), \
            patch.object(capture.time, "monotonic", lambda: port.clock / 1_000_000_000):
        capture.capture(port, ELF, log)
    return log.getvalue()


def replay(text, elf=ELF):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "log"
        path.write_text(text)
        return report.report(path, elf)


class Restart(unittest.TestCase):
    def test_driver_and_replay(self):
        port = Port()
        text = drive(port)
        self.assertIsNone(port.command)
        self.assertEqual(port.pulses[0][0], 250_000_000)
        self.assertEqual([width for _, width in port.pulses], [20_000_000] * 41)
        self.assertEqual(port.idle, [350_000_000] * 40)
        self.assertEqual(port.delays, [d * 1000 for d in report.DELAYS_MS])
        summary = replay(text)
        self.assertEqual(summary["verified"], 63 * 40 + 5)
        self.assertEqual(summary["extra_commits"], 5)
        self.assertEqual(summary["states"]["finished"], 10)
        self.assertEqual(summary["turns"], 40)
        self.assertEqual(summary["max_open_us"], 100040)
        self.assertEqual([row["elapsed_us"] for row in summary["timings"]], port.delays)
        self.assertNotIn(CAUSE, text)
        self.assertNotIn("app_main", text)

    def test_no_command_until_known_boot(self):
        for boot in ([], [READY], ["rst:0x1", READY], [CAUSE, CAUSE, READY],
                     [CAUSE, "ESP-ROM:esp32c6", READY], [CAUSE, "CUT fault=flash", READY],
                     [CAUSE, "Guru Meditation Error", READY], [CAUSE, READY[:-1] + "c"]):
            port = Port()
            port.boot = boot
            with self.subTest(boot=boot), self.assertRaises(SystemExit):
                drive(port)
            self.assertEqual(port.command, "PRIME")

    def test_wrong_image_after_second_reset(self):
        class Swapped(Port):
            def write(self, data):
                size = super().write(data)
                if data == b"GO\n":
                    self.boot[-1] = f"CUT ready elf={'0' * 64}"
                return size

        port = Swapped()
        with self.assertRaisesRegex(SystemExit, "Expected CUT ready"):
            drive(port)
        self.assertEqual(port.command, "CHECK 64")

    def test_abort_on_buffered_fault_before_usb_reset(self):
        class Failed(Port):
            def write(self, data):
                size = super().write(data)
                if data == b"GO\n":
                    self.pending = b"I (88) main_task\r\nCUT fault=6\n"
                return size

        port = Failed()
        with self.assertRaisesRegex(SystemExit, "CUT fault=6"):
            drive(port)
        self.assertEqual(port.turn, 1)
        self.assertEqual(port.delays, [])

    def test_stop_on_bad_check(self):
        class Failed(Port):
            def write(self, data):
                size = super().write(data)
                if data == b"CHECK 64\n":
                    self.queue.appendleft("CUT checked serial=64 state=installed depth=63 "
                                          "verified=62 repair_bytes=4 open_us=5000")
                return size

        port = Failed()
        with self.assertRaisesRegex(ValueError, "verified"):
            drive(port)
        self.assertEqual(port.turn, 1)
        self.assertEqual(port.command, "NEXT")

    def test_replay_rejects_gaps_and_contradictions(self):
        text = drive(Port())
        with self.assertRaises(ValueError):
            replay(text, "0" * 64)
        rows = text.splitlines(keepends=True)
        for i in range(len(rows)):
            with self.subTest(omitted=i), self.assertRaises(ValueError):
                replay("".join(rows[:i] + rows[i + 1:]))
        for old, new in [
                ("primed serial=64", "primed serial=65"),
                ("delay_ms=1 ", "delay_ms=2 "), ("elapsed_us=1000\n", "elapsed_us=999\n"),
                ("armed serial=65", "armed serial=66"), ("checked serial=64", "checked serial=65"),
                ("verified=63", "verified=62"), ("depth=64 verified=64", "depth=64 verified=63"),
                ("installed depth=63 verified=63", "installed depth=64 verified=64"),
                ("state=installed", "state=finished"), ("state=before", "state=other"),
                ("open_us=100001", "open_us=0"), (READY, READY + "\n" + READY),
                (READY, READY + "\nGuru Meditation Error"), ("done depth=0", "done depth=1"),
                ("done depth=0", "done depth=0\n" + READY)]:
            self.assertIn(old, text)
            with self.subTest(change=new), self.assertRaises(ValueError):
                replay(text.replace(old, new, 1))


if __name__ == "__main__":
    unittest.main()
