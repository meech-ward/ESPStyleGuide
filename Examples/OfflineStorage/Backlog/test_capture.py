"""Exercise both USB phases with a fake serial port, including every release."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import unittest

import capture
import fill


BOOT = "01" * 8
SEED = "ab" * 8
ELF = "ee" * 32
TARGET = "cd" * 8
RESET = "rst:0x15 (USB_UART_HPSYS),boot:0x1e"
READY = f"PRELOAD ready elf={ELF} destination={TARGET}"
DONE = f"PRELOAD complete boot={SEED} count=3969 depth=3969 us=1234"
REQUEST = dict(build=dict(elf=ELF), receiver="192.0.2.1", ssid="test")
START = [RESET, f"ROOM boot={BOOT} storage=0 station=0 elf={ELF}", "STORE ready depth=3969 capacity=3969",
         "TIME READY", "TIME OK", f"WIFI READY target=esp32c6 app=room_monitor elf={ELF}",
         "WIFI ip=192.0.2.2", "ROOM HTTP status=0 port=80"]
FIRST = f"STORE rejected boot={BOOT} seq=1 reason=full"


def sample(seq):
    return (f"ROOM seq={seq} ms={5000 * seq} ppm=500 temp_mc=19000 rh_milli=40000 rev=1 limit=900 "
            "streak=0 archive=queued stack=3000 minimum=130000")


def release(boot, seq, depth):
    return f"STORE released boot={boot} seq={seq} depth={depth} us=111 stack=2080"


class Bench(unittest.TestCase):
    def test_arm_exactly_once(self):
        port, output = BytesIO(), StringIO()
        fill.load(port, [READY, RESET, READY, DONE], ELF, TARGET, SEED, output)
        self.assertEqual(port.getvalue(), f"FILL {SEED} 3969\n".encode())
        self.assertEqual(output.getvalue().splitlines(), [READY, DONE])
        for lines in [[READY, DONE], [RESET, DONE], [RESET, READY.replace(ELF, "ab" * 32)],
                      [RESET, READY.replace(TARGET, "00" * 8)], [RESET, RESET, READY]]:
            port = BytesIO()
            with self.subTest(lines=lines), self.assertRaises(SystemExit):
                fill.load(port, lines, ELF, TARGET, SEED, output)
            self.assertFalse(port.getvalue())

    def test_incomplete_fill(self):
        for reply in [READY, "PRELOAD fault=nonempty count=0", DONE.replace(SEED, BOOT), RESET]:
            port = BytesIO()
            with self.subTest(reply=reply), self.assertRaises(SystemExit):
                fill.load(port, [RESET, READY, reply], ELF, TARGET, SEED, StringIO())
            self.assertEqual(port.getvalue(), f"FILL {SEED} 3969\n".encode())

    def test_delayed_selection(self):
        port, log = BytesIO(), StringIO()
        schedule = capture.Drain()

        def records():
            yield from START
            for n in range(1, 13):
                yield sample(n)
                self.assertNotIn(b"SOURCE", port.getvalue())
                yield FIRST.replace("seq=1 ", f"seq={n} ")
            self.assertEqual(port.getvalue().count(b"SOURCE 192.0.2.1\n"), 1)
            yield "WIFI source=ok"
            for n in range(1, 3970):
                yield release(SEED, n, 3969 - n)
            self.assertEqual(port.getvalue().count(b"STATUS"), 40)
            for n in range(13, 20):
                yield sample(n)
                yield release(BOOT, n, 0)
            self.fail("reader kept running after drain")

        with redirect_stdout(log):
            capture.bench.capture_room(port, REQUEST, BytesIO(b"test-only\n"), records(),
                                       observe=schedule, wait_for_rejections=12)
        self.assertTrue(schedule.done)
        self.assertEqual((schedule.rejected, schedule.released, schedule.last), (12, 3976, 19))
        self.assertNotIn("test-only", log.getvalue())

    def test_incomplete_and_unscheduled_runs_fail(self):
        for rows, required in [([FIRST], 0), ([FIRST], 12), ([sample(2)], 12),
                               (["STORE error=1"], 12), ([RESET], 12)]:
            with self.subTest(rows=rows, required=required), redirect_stdout(StringIO()), \
                    self.assertRaises(SystemExit):
                capture.bench.capture_room(BytesIO(), REQUEST, BytesIO(b"test-only\n"), START + rows,
                                           observe=capture.Drain(), wait_for_rejections=required)
        for row in [FIRST, "STORE ready depth=3968 capacity=3969"]:
            with self.assertRaises(SystemExit):
                capture.Drain()(BytesIO(), row)


if __name__ == "__main__":
    unittest.main()
