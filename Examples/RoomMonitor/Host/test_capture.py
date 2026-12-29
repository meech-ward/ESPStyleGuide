"""Drive the room console through a fake serial port and reconcile its actual stdout."""
from contextlib import redirect_stdout
import io
from itertools import chain, count, repeat
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
with patch.object(sys, "path", [str(HERE.parents[1] / "Bench"), str(HERE.parent / "Archive"), *sys.path]):
    import bench
    import test_reconcile as fixture
    from reconcile import reconcile

RESET = "rst:0x15 (USB_UART_HPSYS),boot:0x1e (SPI_FAST_FLASH_BOOT)"
READY = f"WIFI READY target=esp32c6 app=room_monitor elf={fixture.ELF}"
KEY = "capture-only"
COMMANDS = ["CLOCK 1800000000", f"JOIN test\t{KEY}", "SOURCE 192.0.2.9"]
RECORDS = ("ROOM boot=", "ROOM seq=", "ROOM fault=", "ARCHIVE seq=")


class Capture(fixture.RecordedRun):
    def setUp(self):
        # Reuse the AppTest transcript, idle snapshot and two committed rows.
        super().setUp()
        self.expected = [line for line in self.log.splitlines() if line.startswith(RECORDS)]
        self.boot, first, early_ack, *later = self.expected
        self.lines = [
            "unrelated startup", RESET, self.boot, "TIME READY", first, "TIME READY", COMMANDS[0],
            "TIME OK", READY, COMMANDS[1], READY, "WIFI ip=192.0.2.10",
            # A worker receipt can precede the console confirmation and sampler row.
            "ROOM HTTP status=0 port=80", COMMANDS[2], early_ack, "WIFI source=ok",
            f"{first} {KEY}", "unrelated diagnostic", *later,
        ]

    def console(self, lines, *, failure=None, resets=1, **options):
        request = dict(action="room", reset=True, profile="c6", id="fixture", seconds=30,
                       ssid="test", receiver="192.0.2.9", build={"elf": fixture.ELF}, **options)
        serial = MagicMock()
        port = serial.Serial.return_value.__enter__.return_value
        port.write.side_effect = len
        chunks = []
        for line in lines:
            raw = (line + "\r\n").encode()
            if line.startswith("ROOM seq=1 "):
                chunks.extend([raw[:21], b"", raw[21:]])  # Timeout in the middle of a row.
            else:
                chunks.append(raw)
        port.read_until.side_effect = chain(chunks, repeat(b"", 125))
        ticks = count()
        out = io.StringIO()
        source = io.BytesIO((KEY + "\n").encode())
        with patch.dict(sys.modules, serial=serial), patch.object(bench, "locate", return_value="fixture"), \
                patch.object(bench, "time") as clock, redirect_stdout(out):
            clock.time.return_value = 1800000000
            clock.monotonic.side_effect = lambda: next(ticks) / 4
            if failure:
                with self.assertRaisesRegex(SystemExit, failure):
                    bench.console(request, source)
            else:
                bench.console(request, source)
        self.assertEqual(port.reset_input_buffer.call_count, resets)
        for private in [KEY, "unrelated", *COMMANDS]:
            self.assertNotIn(private, out.getvalue())
        writes = []
        for call in port.write.call_args_list:
            raw = call.args[0].decode()
            self.assertTrue(raw.startswith("\n") and raw.endswith("\n"))
            writes.append(raw[1:-1])
        return writes, out.getvalue().splitlines()

    def test_capture_through_provisioning(self):
        writes, rows = self.console(self.lines)
        self.assertEqual(writes, COMMANDS)
        self.assertEqual([row for row in rows if row.startswith(RECORDS)], self.expected)
        result = reconcile(rows, self.state, self.db, fixture.ELF)
        self.assertEqual(result, dict(boot=fixture.BOOT, conversions=5, stored=2, confirmed=1,
                                     observed=fixture.OBSERVED,
                                     stored_without_ack=[4], unconfirmed_absent=[5],
                                     dropped=dict(no_source=1, full=1), fault_reports_before_last=2))

    def test_restart_during_hold_and_drain(self):
        boot = fixture.BOOT
        other = "1" * 16
        setup = [row for row in self.lines[:self.lines.index("WIFI source=ok") + 1]
                 if not row.startswith("ARCHIVE seq=")]
        release = f"STORE released boot={boot} seq=1 depth=0 us=12 stack=999"
        saved = f"STORE saved boot={boot} seq=2 depth=1 us=11 stack=999"
        second = next(row for row in self.expected if row.startswith("ROOM seq=2 "))
        cut = [*setup, release, "WIFI disconnected reason=8", "WIFI drop=ESP_OK", saved, second]
        resume = [row.replace(boot, other) for row in setup]
        options = dict(drop_after=1, hold=True, restart_at=2, drain_after=1)
        sends, rows = self.console([*cut, *resume, release, release.replace(boot, other)],
                                    resets=2, **options)
        self.assertEqual(sends, COMMANDS + ["HOLD"] + COMMANDS)
        self.assertIn(saved, rows)
        self.assertEqual(rows[-1], release.replace(boot, other))
        self.console([*cut, *resume, release], resets=2, failure="Missing durable", **options)
        self.console([*cut, *setup], resets=2, failure="distinct boot", **options)
        self.console(cut[:-1], failure="requested save", **options)
        self.console([*setup, "STORE error=1"], failure="Storage failure")
        self.console([*setup, f"STORE rejected boot={boot} seq=2 reason=full"], failure="Storage failure")

    def test_pre_reset_bytes(self):
        stale = [self.boot, "TIME READY", "TIME OK", READY, "partialESP-ROM:esp32c6-20220919"]
        writes, rows = self.console(stale + self.lines)
        self.assertEqual(writes, COMMANDS)
        self.assertEqual(rows.count(self.boot), 1)
        writes, _ = self.console(stale, failure="USB reset")
        self.assertFalse(writes)
        writes, _ = self.console([*self.lines, RESET], failure="restarted")
        self.assertEqual(writes, COMMANDS)

    def test_missing_or_invalid_boot_prevents_provisioning(self):
        for boot in [None, self.boot.replace(fixture.BOOT, "0" * 16),
                     self.boot.replace("station=0", "station=1"), self.boot.replace(fixture.ELF, "1" * 64)]:
            with self.subTest(boot=boot):
                lines = self.lines.copy()
                if boot is None:
                    lines.remove(self.boot)
                else:
                    lines[lines.index(self.boot)] = boot
                writes, _ = self.console(lines, failure="boot")
                self.assertEqual(writes, [])

    def test_wrong_running_image_stops_before_join(self):
        lines = [row.replace(fixture.ELF, "1" * 64) if row == READY else row for row in self.lines]
        writes, _ = self.console(lines, failure="firmware")
        self.assertEqual(writes, COMMANDS[:1])

    def test_do_not_filter_a_fatal_diagnostic(self):
        for row in ("Guru Meditation Error", "assert failed: fake", "Brownout detector was triggered",
                    "abort() was called at PC 0", "CORRUPT HEAP: fake", "ESP-ROM:esp32c6", "Rebooting..."):
            with self.subTest(diagnostic=row):
                self.console([*self.lines, row + " " + KEY], failure="fault|restarted")

    def test_restart_and_timeout(self):
        lines = self.lines.copy()
        lines.insert(lines.index(self.expected[-2]), self.boot)
        writes, _ = self.console(lines, failure="restart")
        self.assertEqual(writes, COMMANDS)
        lines = [row for row in self.lines if row != "WIFI source=ok"]
        writes, _ = self.console(lines, failure="deadline.*receiver")
        self.assertEqual(writes, COMMANDS)


if __name__ == "__main__":
    unittest.main()
