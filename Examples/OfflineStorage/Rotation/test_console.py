"""Drive the rotation observer offline with a simulated USB peer and monotonic clock."""
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import console

BOOT = "1234" * 4
HEADER = f"ROOM boot={BOOT} storage=0 station=0 elf={'a' * 64}\n"
READ = (f"READ boot={BOOT} revision=1 limit=900 default=0 ppm=500 fault=0 warning=normal "
        "latest=none storage_fault=0 uncertain=0 armed=1 roundtrip_us=32000")
AUTO = READ.replace("armed=1", "armed=0")
SAVED = "SET ppm=900 att=0 roundtrip_us=40000"
PASS = "END PASS"
CONNECTED = "CONNECTED target=RoomAir"


def sample(seq):
    return (f"ROOM seq={seq} ms={seq * 4740} ppm=500 temp_mc=21000 rh_milli=50000 "
            "rev=1 limit=900 streak=0 archive=queued stack=3000 minimum=130000\n")


def append(seq, erase):
    return f"APPEND seq={seq} begin_us={seq * 100} end_us={seq * 100 + 99} erases={erase}\n"


class Clock:
    us = 0
    advance = None

    def monotonic_ns(self):
        return self.us * 1000

    def monotonic(self):
        return self.us / 1_000_000

    def sleep(self, seconds):
        self.us += round(seconds * 1_000_000)
        if self.advance:
            self.advance(self.us)


class Port:
    def __init__(self, clock):
        self.clock = clock
        self.commands = []
        self.pending = []
        self.replies = {
            "CONNECT": [AUTO, CONNECTED, PASS],
            "READ": [READ, PASS],
            "SET 900": [SAVED, PASS],
            "DISCONNECT": ["DOWN reason=534", PASS],
        }

    def write(self, data):
        if self.pending:
            raise AssertionError("command before END")
        command = data.decode("ascii").strip()
        self.commands.append((command, self.clock.us))
        self.pending = list(self.replies[command])
        return len(data)

    def read_until(self, *, size):
        if not self.pending:
            self.clock.sleep(.25)
            return b""
        row = self.pending.pop(0)
        if row.startswith("END "):
            self.clock.sleep(.05)
        return (row + "\r\n").encode("ascii")


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.log = Clock(), StringIO()
        self.port = Port(self.clock)
        for module in console, console.bench:
            clock = patch.object(module, "time", self.clock)
            clock.start()
            self.addCleanup(clock.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.monitor, self.writes, self.done = (Path(directory.name) / name
                                                for name in ("monitor", "writes", "captured.json"))

    def capture(self):
        console.capture(self.port, self.monitor, self.writes, self.log)

    def burst(self):
        console.Console(self.port, self.log, BOOT).burst(5, 100_000, lambda: True)

    def test_live_schedule_and_time_envelopes(self):
        # The files appear after the observer starts. Vary sample cadence enough
        # to miss the second erase if the observer extrapolates a whole sector.
        arrivals = [0] + [200_000 + (n - 1) * 4_790_000 for n in range(1, 70)]
        sequence = 0

        def advance(us):
            nonlocal sequence
            if us >= arrivals[sequence + 1]:
                sequence += 1
                if sequence == 69:
                    self.done.touch()
                    self.clock.advance = None
                    return
                if sequence == 1:
                    self.monitor.write_text(HEADER)
                with self.monitor.open("a") as monitor, self.writes.open("a") as writes:
                    monitor.write(sample(sequence))
                    writes.write(append(sequence, int(sequence in (2, 65))))

        self.clock.advance = advance
        self.capture()
        burst = ["READ", "SET 900"] * 18
        self.assertEqual([c for c, us in self.port.commands], ["CONNECT"] + burst * 3 + ["DISCONNECT"])
        self.assertEqual(self.port.commands[0][1], arrivals[1])
        log = self.log.getvalue().splitlines()
        starts = [r for line in log if (r := console.BEGIN.fullmatch(line))]
        ends = [r for line in log if (r := console.END.fullmatch(line))]
        self.assertEqual(len(starts), len(self.port.commands))
        self.assertEqual(len(ends), len(starts))
        for start, end, (command, us) in zip(starts, ends, self.port.commands):
            self.assertEqual(start["command"], command.split()[0])
            self.assertEqual(start["ppm"], "900" if command.startswith("SET") else None)
            self.assertEqual(int(start["start_us"]), us)
            self.assertEqual(int(end["end_us"]), us + 50_000)
            self.assertEqual(end["result"], "PASS")
        for n, target in enumerate((5, 65, 68)):
            group = starts[1 + n * len(burst):1 + (n + 1) * len(burst)]
            self.assertEqual({int(row["target"]) for row in group}, {target})
            offset = int(group[0]["start_us"]) - arrivals[target - 1]
            self.assertTrue(3_800_000 <= offset <= 3_840_000)
        self.assertEqual(log[:4], ["BEGIN target=0 command=CONNECT start_us=200000", AUTO,
                                   CONNECTED, "END PASS end_us=250000"])
        self.assertIn(SAVED, log)
        self.assertIn(READ, log)

    def test_wait_for_complete_lines_and_single_boot(self):
        monitor = BytesIO((HEADER + sample(1) + sample(2).rstrip()).encode())
        writes = BytesIO((append(1, 0) + append(2, 1).rstrip()).encode())
        schedule = console.Schedule()
        schedule.update(monitor, writes)
        self.assertEqual((schedule.sequence, schedule.first), (1, None))
        for stream in monitor, writes:
            position = stream.tell()
            stream.seek(0, 2)
            stream.write(b"\n")
            stream.seek(position)
        schedule.update(monitor, writes)
        self.assertEqual((schedule.sequence, schedule.first), (2, 2))
        self.assertIsNone(schedule.due_us())
        for text in HEADER, sample(4), "ROOM BLE unavailable=1\n":
            with self.assertRaises(SystemExit):
                schedule.update(BytesIO(text.encode()), writes)

    def test_late_writes_file_and_completion_during_read(self):
        self.monitor.write_text(HEADER + sample(1))

        def advance(us):
            if not self.writes.exists():
                self.assertEqual(self.port.commands, [("CONNECT", 0)])
                self.writes.write_text(append(1, 1))
                with self.monitor.open("a") as stream:
                    stream.write(sample(2) + sample(3))
            if self.port.commands[-1][0] == "READ":
                self.done.touch()
            self.assertLess(us, 6_000_000)

        self.clock.advance = advance
        self.capture()
        self.assertEqual([cmd for cmd, _ in self.port.commands], ["CONNECT", "READ", "DISCONNECT"])

    def test_reconnect_and_no_private_rows(self):
        self.port.replies["READ"] = ["JOIN private", "FAIL stage=private status=3",
                                     "DOWN reason=520", AUTO, CONNECTED,
                                     READ.replace("latest=none", "latest=saved"), PASS]
        self.burst()
        self.assertNotIn("private", self.log.getvalue())
        self.assertIn("DOWN reason=520", self.log.getvalue())
        self.assertEqual(self.port.commands, [("READ", 0), ("SET 900", 50_000)])

    def test_invalid_reads_never_produce_an_edit(self):
        for rows in ([AUTO], [READ, READ], [READ, "DOWN reason=520"], [READ.replace(BOOT, "b" * 16)],
                     [READ.replace("latest=none", "latest=failed")], [READ.replace("uncertain=0", "uncertain=1")],
                     [READ.replace("storage_fault=0", "storage_fault=1")], [READ, READ + " private"],
                     [READ.replace("900", "-1")], [READ.replace("900", "399")], [READ.replace("900", "5001")]):
            with self.subTest(rows=rows), self.assertRaises(SystemExit):
                self.clock.us = 0
                self.port.replies["READ"] = rows + [PASS]
                self.burst()
        self.assertTrue(all(name == "READ" for name, us in self.port.commands))
        self.assertNotIn("private", self.log.getvalue())

    def test_contradictory_set_results(self):
        for rows in ([], [SAVED, SAVED], [SAVED.replace("900", "901")], [SAVED.replace("att=0", "att=129")]):
            with self.subTest(rows=rows), self.assertRaises(SystemExit):
                self.clock.us = 0
                self.port.replies["SET 900"] = rows + [PASS]
                self.burst()

    def test_write_exact_limit_and_stop_on_failure(self):
        for limit in ("0", "400", "5000"):
            self.clock.us = 0
            self.port.replies["READ"] = [READ.replace("900", limit), PASS]
            self.port.replies[f"SET {limit}"] = [SAVED.replace("900", limit), PASS]
            self.burst()
            self.assertEqual(self.port.commands[-1], (f"SET {limit}", 50_000))
        self.port.replies["READ"] = [READ, "END FAIL"]
        console.Console(self.port, self.log, BOOT).burst(5, 1_000_000, lambda: True)
        self.assertEqual(self.port.commands[-1], ("READ", 100_000))
        self.port.replies["READ"] = [READ, PASS]
        self.port.replies["SET 900"] = [SAVED.replace("att=0", "att=129"), "END FAIL"]
        console.Console(self.port, self.log, BOOT).burst(5, 1_000_000, lambda: True)
        self.assertEqual(self.port.commands[-1], ("SET 900", 200_000))
        self.assertIn("END FAIL end_us=250000", self.log.getvalue())

    def test_wrong_peer_disconnects_and_timeout_never_overlaps(self):
        self.monitor.write_text(HEADER + sample(1))
        self.writes.touch()
        self.port.replies["CONNECT"] = [AUTO.replace(BOOT, "b" * 16), CONNECTED, PASS]
        with self.assertRaisesRegex(SystemExit, "boot"):
            self.capture()
        self.assertEqual(self.port.commands, [("CONNECT", 0), ("DISCONNECT", 50_000)])
        self.port.replies["CONNECT"] = [AUTO, CONNECTED]
        with self.assertRaisesRegex(SystemExit, "completion"):
            self.capture()
        self.assertEqual(self.port.commands[2:], [("CONNECT", 100_000)])

    def test_three_hour_stop(self):
        self.monitor.write_text(HEADER + sample(1))
        self.writes.touch()
        self.clock.advance = lambda us: setattr(self.clock, "us", 10_800_000_000) if us > 50_000 else None
        self.capture()
        self.assertEqual(self.port.commands, [("CONNECT", 0), ("DISCONNECT", 10_800_000_000)])


if __name__ == "__main__":
    unittest.main()
