"""Test runner checks without SSH, serial devices or toolchains."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, PropertyMock, call, patch

import bench


class HardwareChecks(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.build = Path(root.name)
        self.doc = {
            "extra_esptool_args": {"chip": "esp32s3"},
            "flash_settings": {"flash_size": "8MB"},
            "write_flash_args": ["--flash-mode", "dio", "--flash-size", "8MB", "--flash-freq", "40m"],
            "flash_files": {"0x0": "boot.bin", "0x8000": "table.bin", "0x10000": "sense.bin"},
        }
        self.write_doc()
        elf = b"local build"
        for path in ("boot.bin", "table.bin", "sense.elf"):
            (self.build / path).write_bytes(elf)
        binary = bytearray(256)
        binary[0] = 0xe9
        binary[2:4] = bytes([2, 0x30])
        binary[12] = 9
        (self.build / "boot.bin").write_bytes(binary)
        binary[32:36] = bytes.fromhex("3254cdab")
        binary[176:208] = bytes.fromhex(bench.digest(elf))
        (self.build / "sense.bin").write_bytes(binary)

    def write_doc(self):
        (self.build / "flasher_args.json").write_text(json.dumps(self.doc))

    def test_target_or_capacity(self):
        for other in ("plus", "c6", "thalow"):
            with self.assertRaises(SystemExit):
                bench.image(self.build, other)
        build, parts = bench.image(self.build, "sense")
        self.assertEqual(build["elf"], bench.digest(b"local build"))
        self.assertEqual(len(parts), 3)

    def test_swapped_s3_image_with_same_elf(self):
        for name in ("boot.bin", "sense.bin"):
            path = self.build / name
            original = path.read_bytes()
            path.write_bytes(original[:3] + bytes([0x40]) + original[4:])
            with self.assertRaisesRegex(SystemExit, "flash header"):
                bench.image(self.build, "sense")
            path.write_bytes(original)

    def test_stale_artifacts(self):
        (self.build / "sense.elf").write_bytes(b"new build")
        with self.assertRaisesRegex(SystemExit, "ELF"):
            bench.image(self.build, "sense")

    def test_https_build_swapped_while_rebuilding(self):
        root = self.build / "ca.pem"
        pem = b"-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----\n"
        old = pem.replace(b"YWJj", b"ZGVm")
        app = self.build / "sense.bin"
        original = app.read_bytes() + b"-----BEGIN CERTIFICATE-----\0"
        app.write_bytes(original + old)
        root.write_bytes(pem)
        with self.assertRaisesRegex(SystemExit, "Embedded certificate"):
            bench.image(self.build, "sense")
        app.write_bytes(original + pem)
        bench.image(self.build, "sense")
        selected = self.build / "from-peer.pem"
        selected.write_bytes(old)
        with self.assertRaisesRegex(SystemExit, "Embedded certificate"):
            bench.image(self.build, "sense", selected)
        selected.write_bytes(pem.replace(b"\n", b"\r\n"))
        bench.image(self.build, "sense", selected)
        app.write_bytes(original + pem + old)
        with self.assertRaisesRegex(SystemExit, "Embedded certificate"):
            bench.image(self.build, "sense", selected)
        selected.write_bytes(b"")
        with self.assertRaisesRegex(SystemExit, "one public"):
            bench.image(self.build, "sense", selected)

    def test_unexpected_partition(self):
        self.doc["flash_files"]["0x4000"] = "extra.bin"
        self.write_doc()
        with self.assertRaisesRegex(SystemExit, "partition"):
            bench.image(self.build, "sense")

    def test_corrupt_transfer_never_reaches_esptool(self):
        build, files = bench.image(self.build, "sense")
        with patch("bench.run_tool") as tool:
            with self.assertRaisesRegex(SystemExit, "Damaged"):
                bench.flash({"build": build}, io.BytesIO(b"".join(files.values())[:-1]))
            tool.assert_not_called()

    def test_physical_flash_mismatch_prevents_write(self):
        build, files = bench.image(self.build, "sense")
        request = dict(profile="sense", id="fixture", build=build)
        with patch("bench.locate", return_value="test"), patch("bench.subprocess.run") as run, \
                patch("sys.stdout", io.StringIO()):
            run.return_value.returncode = 0
            run.return_value.stdout = "Chip type: ESP32-S3\nDetected flash size: 16MB\n"
            with self.assertRaisesRegex(SystemExit, "Physical flash size mismatch"):
                bench.flash(request, io.BytesIO(b"".join(files.values())))
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], "flash-id")

    def test_thalow_probe_never_restarts_factory_app(self):
        with patch("bench.locate", return_value="test"), patch("bench.subprocess.run") as run, \
                patch("sys.stdout", io.StringIO()):
            run.return_value.returncode = 0
            run.return_value.stdout = "Chip type: ESP32-S3\nDetected flash size: 16MB\n"
            request = dict(profile="thalow", id="fixture")
            bench.run_tool(request, "flash-id")
            self.assertEqual(run.call_args.args[0][-3:], ["--after", "no-reset", "flash-id"])
            bench.run_tool(request, "write-flash")
            self.assertNotIn("--after", run.call_args.args[0])

    def test_missing_or_ambiguous(self):
        for candidates in ([], [("fixture", "one"), ("fixture", "two")]):
            with patch("bench.devices", return_value=candidates), self.assertRaises(SystemExit):
                bench.locate("fixture")

    def test_no_provisioning_on_wrong_firmware(self):
        build, _ = bench.image(self.build, "sense")
        request = dict(action="join", id="fixture", build=build, seconds=1, ssid="test")
        with patch.dict(sys.modules, {"serial": MagicMock()}) as modules, \
                patch("bench.locate", return_value="test"):
            port = modules["serial"].Serial.return_value.__enter__.return_value
            port.read_until.return_value = b"WIFI READY target=esp32s3 app=other elf=123\n"
            with self.assertRaisesRegex(SystemExit, "Wrong running"):
                bench.console(request, io.BytesIO(b"test-only\n"))
            port.write.assert_not_called()


class ConsoleChecks(unittest.TestCase):
    def setUp(self):
        self.serial = MagicMock()
        self.port = self.serial.Serial.return_value.__enter__.return_value
        # Record control line changes alongside buffer, delay and read calls.
        type(self.port).dtr = PropertyMock(side_effect=self.port.set_dtr)
        type(self.port).rts = PropertyMock(side_effect=self.port.set_rts)
        self.port.read_until.side_effect = [b"ROM\r\n", b"WIO begin\n", b"WIO ready\n"]

    def capture(self, **options):
        request = dict(action="console", id="fixture", seconds=2, until="^WIO ready", **options)
        with patch.dict(sys.modules, {"serial": self.serial}), \
                patch("bench.locate", return_value="test") as locate, \
                patch("bench.time.sleep", self.port.sleep), patch("sys.stdout", io.StringIO()) as out:
            bench.console(request, io.BytesIO())
            locate.assert_called_once_with("fixture")
            self.assertEqual(out.getvalue(), "ROM\nWIO begin\nWIO ready\n")

    def test_console_only_reads_by_default(self):
        self.capture()
        self.assertEqual(self.port.mock_calls, [call.read_until(size=4096)] * 3)

    def test_reset_clears_stale_input_before_pulse_and_keeps_first_row(self):
        self.capture(reset=True)
        self.assertEqual(self.port.mock_calls, [
            call.reset_input_buffer(), call.set_dtr(False), call.set_rts(True),
            call.sleep(.18), call.set_rts(False),
        ] + [call.read_until(size=4096)] * 3)

    def test_interrupted_reset_releases_rts(self):
        self.port.sleep.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.capture(reset=True)
        self.assertEqual(self.port.set_rts.call_args_list, [call(True), call(False)])
        self.port.read_until.assert_not_called()
        self.port.write.assert_not_called()

    def test_cli_requests_reset_only_when_explicit(self):
        argv = ["bench.py", "--host", "test", "--id", "fixture", "--profile", "c6", "console"]
        for options in ([], ["--reset"]):
            with self.subTest(options=options), patch.object(sys, "argv", argv + options), \
                    patch("bench.subprocess.run") as run:
                run.return_value.returncode = 0
                with self.assertRaises(SystemExit) as exit:
                    bench.main()
                self.assertEqual(exit.exception.code, 0)
                request = json.loads(run.call_args.kwargs["input"].splitlines()[-1])
                self.assertEqual(request["id"], "fixture")
                self.assertEqual(request["reset"], bool(options))

    def test_reset_requires_receive_only_console_before_ssh(self):
        argv = ["bench.py", "--host", "test", "--id", "fixture", "--profile", "c6", "--reset"]
        with patch("bench.subprocess.run") as run:
            for options in (["list"], ["probe"], ["flash"], ["join"],
                            ["console", "--send", "STATUS"], ["console", "--send", ""]):
                with self.subTest(options=options), patch.object(sys, "argv", argv + options), \
                        self.assertRaisesRegex(SystemExit, "receive-only console"):
                    bench.main()
            run.assert_not_called()


class RoomChecks(unittest.TestCase):
    base = ["bench.py", "--host", "test", "--id", "fixture", "--profile", "c6", "room", "build",
            "--ca", "ca.pem", "--receiver", "192.0.2.9", "--reset"]

    def test_room_requires_the_specific_board_and_an_explicit_reset(self):
        for flag, count in [("--reset", 1), ("--ca", 2), ("--receiver", 2)]:
            argv = self.base.copy()
            pos = argv.index(flag)
            del argv[pos:pos+count]
            with self.subTest(missing=flag), patch.object(sys, "argv", argv), \
                    patch("bench.subprocess.run") as run, self.assertRaisesRegex(SystemExit, "Room Monitor"):
                bench.main()
            run.assert_not_called()
        for argv in (self.base + ["--drop-after", "0"], self.base + ["--require-backlog"],
                     self.base + ["--send", "STATUS"],
                     self.base + ["--receiver", "0.0.0.0"], self.base + ["--profile", "sense"],
                     self.base[:7] + ["join", "build", "--drop-after", "3"]):
            with self.subTest(argv=argv), patch.object(sys, "argv", argv), \
                    patch("bench.subprocess.run") as run, self.assertRaises(SystemExit):
                bench.main()
            run.assert_not_called()

    def test_room_stages_a_checked_build_and_one_input_line(self):
        for name in (b"room_monitor", b"air_display"):
            files = {"0x10000": b"\0"*80 + name + b"\0"*20}
            argv = self.base + ["--drop-after", "3", "--require-backlog"]
            with self.subTest(name=name), patch.object(sys, "argv", argv), \
                    patch("bench.image", return_value=({"elf": "1"*64}, files)) as image, \
                    patch("bench.subprocess.run") as run, patch.object(sys, "stdin") as source, \
                    self.assertRaises(SystemExit) as exit:
                source.isatty.return_value = False
                source.buffer = io.BytesIO(b"test-only\n")
                run.return_value.returncode = 0
                bench.main()
            image.assert_called_once_with(Path("build"), "c6", Path("ca.pem"))
            if name != b"room_monitor":
                run.assert_not_called()
                self.assertIn("Room Monitor image", str(exit.exception))
                continue
            self.assertEqual(exit.exception.code, 0)
            request, data = run.call_args.kwargs["input"].removeprefix(Path(bench.__file__).read_bytes()).split(b"\n", 1)
            self.assertEqual(data, b"test-only\n")
            self.assertNotIn(b"test-only", request)
            self.assertEqual(json.loads(request)["receiver"], "192.0.2.9")
            self.assertEqual(json.loads(request)["drop_after"], 3)
            self.assertTrue(json.loads(request)["require_backlog"])

    def test_only_complete_room_diagnostics_are_forwarded(self):
        retry = ("RETRY seq=2 wait_us=123 first_us=84000 first=transport waiting=3 "
                 "backoff_us=250000 second_us=87000 result=ack")
        edit = "BLE edit att=0 service_us=1234"
        good = [retry, "ARCHIVE open tls=-123 flags=0", "ARCHIVE open tls=0 flags=-1",
                edit, edit + " stack=4321"]
        bad = [retry.replace("transport", "unknown"), retry.replace("ack", "ok"),
               retry.replace("waiting=3", "waiting=-1"), retry.replace("first_us=84000", "first_us="),
               "ARCHIVE open tls=-123 flags=unknown", edit + " stack=-1"]
        for line in good:
            self.assertTrue(bench.ROOM_ROW.fullmatch(line))
        for line in bad + [row + " private" for row in good]:
            self.assertIsNone(bench.ROOM_ROW.fullmatch(line))

    def test_backlog_at_disconnect(self):
        elf = "1"*64
        request = dict(build={"elf": elf}, ssid="test", receiver="192.0.2.9",
                       drop_after=1, require_backlog=True)
        start = ["rst:0x15 (USB_UART_HPSYS),boot:0x1e (SPI_FAST_FLASH_BOOT)",
                 f"ROOM boot=0000000000000001 storage=0 station=0 elf={elf}",
                 "TIME READY", "TIME OK", f"WIFI READY target=esp32c6 app=room_monitor elf={elf}",
                 "WIFI ip=192.0.2.10", "ROOM HTTP status=0 port=80", "WIFI source=ok"]
        first = "ARCHIVE seq=1 result=ack us=123 minimum=456 stack=789"
        offer = ("ROOM seq=2 ms=9400 ppm=420 temp_mc=24000 rh_milli=30000 rev=1 limit=1000 "
                 "streak=0 archive=queued stack=456 minimum=789")
        done = "ARCHIVE seq=2 result=transport us=456 minimum=400 stack=678"
        diagnostic = ("RETRY seq=2 wait_us=123 first_us=456 first=transport waiting=0 "
                      "backoff_us=0 second_us=0 result=transport")
        down = "WIFI disconnected reason=8 rssi=-45"
        def trial(rows):
            lines = [*start, *rows, "WIFI ip=192.0.2.10", first.replace("seq=1", "seq=3")]
            with patch("sys.stdout", io.StringIO()) as output:
                bench.capture_room(MagicMock(), request, io.BytesIO(b"test-only\n"), lines)
            return output.getvalue().splitlines()

        capture = trial([offer, first, down, "WIFI drop=ESP_OK", done, diagnostic, diagnostic + " private"])
        self.assertIn(diagnostic, capture)
        self.assertNotIn(diagnostic + " private", capture)
        for rows in ([first, down, offer], [offer.replace("queued", "full"), first, down],
                     [offer, first, done, down], [done, offer, first, down]):
            with self.subTest(rows=rows), self.assertRaisesRegex(SystemExit, "No outstanding"):
                trial([*rows, "WIFI drop=ESP_OK"])

    def test_request_one_drop_then_require_the_new_lease_and_a_receipt(self):
        elf = "1"*64
        request = dict(build={"elf": elf}, ssid="test", receiver="192.0.2.9", drop_after=2)
        begin = ["rst:0x15 (USB_UART_HPSYS),boot:0x1e (SPI_FAST_FLASH_BOOT)",
                 f"ROOM boot=0000000000000001 storage=0 station=0 elf={elf}",
                 "TIME READY", "TIME OK", f"WIFI READY target=esp32c6 app=room_monitor elf={elf}",
                 "WIFI ip=192.0.2.10", "ROOM HTTP status=0 port=80", "WIFI source=ok"]
        def ack(n):
            return f"ARCHIVE seq={n} result=ack us=123 minimum=456 stack=789"

        recover = ["WIFI disconnected reason=8 rssi=-45", "WIFI drop=ESP_OK", "WIFI ip=192.0.2.10", ack(3)]
        def trial(rows):
            port = MagicMock()
            def script():
                yield from begin
                yield ack(1)
                self.assertEqual(port.write.call_count, 3)
                yield ack(2)
                self.assertEqual(port.write.call_args, call(b"\nDROP\n"))
                yield from rows

            with patch("sys.stdout", io.StringIO()):
                bench.capture_room(port, request, io.BytesIO(b"test-only\n"), script())
            self.assertEqual(port.write.call_count, 4)

        with self.assertRaisesRegex(SystemExit, "receipt"):
            trial([*recover[:3], ack(2)])
        trial(recover + [ack(4), ack(5)])
        trial([recover[1], recover[0], *recover[2:]])
        for i in range(len(recover)):
            with self.subTest(missing=i), self.assertRaisesRegex(SystemExit, "recovery evidence"):
                trial(recover[:i] + recover[i+1:])
        with self.assertRaisesRegex(SystemExit, "recovery evidence"):
            trial([*recover[:2], ack(3), recover[2]])


if __name__ == "__main__":
    unittest.main()
