"""Replay both USB consoles and exercise provisioning against a fake radio."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

import configure
import trial
from replay import check


ROOT = Path(__file__).parent / "results"
ELF = json.loads((ROOT / "image.json").read_bytes())["elf"]
DIAGNOSTIC = json.loads((ROOT / "diagnostic/image.json").read_bytes())["elf"]
SHORT = json.loads((ROOT / "short/image.json").read_bytes())["elf"]
LONG = json.loads((ROOT / "large/image.json").read_bytes())["elf"]
FIRST = json.loads((ROOT / "first/image.json").read_bytes())["elf"]


class Reset(unittest.TestCase):
    ready = f"UART READY rx=4 tx=5 baud=115200 elf={ELF}".encode("ascii")

    def setUp(self):
        self.now = 0
        clock = patch.object(trial, "time")
        timer = clock.start()
        self.addCleanup(clock.stop)
        timer.monotonic.side_effect = lambda: self.now
        timer.sleep.side_effect = self.advance
        self.output = io.StringIO()

    def advance(self, seconds):
        self.now += seconds

    def port(self, chunks, timeout=.025):
        p = Mock(timeout=timeout)
        source = iter(chunks)

        def read(size):
            self.assertEqual(p.timeout, 0)
            self.assertLess(self.now, 4)
            return next(source, b"")

        p.read.side_effect = read
        return p

    def test_delayed_split_and_reverse_arrival(self):
        ap = self.port([b"boot\r\n"] + [b""] * 30 + [self.ready[:2], self.ready[2:], b"\r", b"\n"])
        sta = self.port([self.ready + b"\n"], .5)
        with redirect_stdout(self.output):
            trial.reset({"ap": ap, "sta": sta}, ELF)
        self.assertEqual(self.output.getvalue(), "".join(f"{role} {self.ready.decode()}\n"
                                                        for role in ("ap", "sta")))
        for p, timeout in [(ap, .025), (sta, .5)]:
            p.write.assert_called_once_with(b"\nHELLO\n")
            p.reset_input_buffer.assert_called_once_with()
            self.assertEqual(p.timeout, timeout)
        sta.read.assert_called_once()

    def test_missing_or_unterminated(self):
        for chunks in ([], [self.ready + b"\r"], [b"private\nUART READY rx=4"]):
            with self.subTest(chunks=chunks), redirect_stdout(self.output):
                self.now = 0
                sta = self.port(chunks, 2.5)
                with self.assertRaisesRegex(RuntimeError, "^sta: missing or incomplete UART READY prompt$"):
                    trial.reset({"sta": sta}, ELF)
                self.assertTrue(2.8 <= self.now < 2.9)  # reset delays plus the 2 s budget
                self.assertEqual(sta.timeout, 2.5)
                sta.write.assert_called_once_with(b"\nHELLO\n")
                self.assertEqual(self.output.getvalue(), "")

    def test_mismatch_fails_before_later_success(self):
        for wrong in (self.ready.replace(ELF.encode(), SHORT.encode()), self.ready.replace(b"rx=4", b"rx=8")):
            with self.subTest(wrong=wrong), redirect_stdout(self.output):
                ap = self.port([])
                sta = self.port([b"private\n" + wrong + b"\n", self.ready + b"\n"], .5)
                with self.assertRaisesRegex(RuntimeError, "^sta: UART READY firmware or serial profile mismatch$"):
                    trial.reset({"ap": ap, "sta": sta}, ELF)
                for p, timeout in [(ap, .025), (sta, .5)]:
                    p.read.assert_called_once()
                    p.write.assert_called_once_with(b"\nHELLO\n")
                    self.assertEqual(p.timeout, timeout)
                self.assertEqual(self.output.getvalue(), "")

    def test_conflicting_prompts_in_one_read(self):
        wrong = self.ready.replace(ELF.encode(), SHORT.encode())
        for other in (wrong, self.ready):
            with self.subTest(other=other), redirect_stdout(self.output):
                ap = self.port([self.ready + b"\n" + other + b"\n"])
                self.assertRaisesRegex(RuntimeError, "^ap:", trial.reset, {"ap": ap}, ELF)
                self.assertEqual(self.output.getvalue(), "")

    def test_usb_read_error_restores_both_timeouts(self):
        ap = self.port([], .5)
        sta = self.port([], 2.5)
        sta.read.side_effect = OSError("port unavailable")
        self.assertRaisesRegex(OSError, "port unavailable", trial.reset, {"ap": ap, "sta": sta}, ELF)
        self.assertEqual((ap.timeout, sta.timeout), (.5, 2.5))
        for p in (ap, sta):
            p.write.assert_called_once_with(b"\nHELLO\n")

    def test_unbounded_noise(self):
        ap = self.port([b"x" * 2048, b"x"])
        self.assertRaisesRegex(RuntimeError, "^ap: overlong USB line$", trial.reset, {"ap": ap}, ELF)
        self.assertEqual(ap.read.call_count, 2)


class Capture(unittest.TestCase):
    def test_recordings(self):
        for name, args in [
            ("2026-12-20/resume", (ELF, 255, "resume")),
            ("2026-12-20/station", (ELF, 255, "station-stop")),
            ("2026-12-20/repeat", (ELF, 255, "station-stop")),
            ("2026-12-20/reverse", (ELF, 255, "station-stop", "ap")),
            ("diagnostic/reason", (DIAGNOSTIC, 255, "diagnostic")),
            ("cut2", (ELF, 255, "cut")),
            ("cut3", (ELF, 255, "cut")),
            ("after-cut", (ELF, 255, "wire")),
            ("restored", (ELF, 255, "wire", "ap", True)),
            ("paced-ap", (ELF, 255, "wire", "ap")),
            ("paced-sta", (ELF, 255, "wire")),
            ("paced-reverse", (ELF, 255, "wire", "ap", True)),
            ("paced-loss", (ELF, 255, "wire", "sta", True)),
            ("paced-last", (ELF, 255, "wire", "ap")),
            ("recover", (ELF, 255, "wire", "sta", True)),
            ("reconnect", (ELF, 255, "wire", "ap", True, True)),
            ("confirm", (ELF, 255, "wire", "sta", False, False, 11)),
            ("short/small-sta", (SHORT, 255, "wire")),
            ("short/small-loss", (SHORT, 255, "wire", "sta", True)),
            ("short/small-reverse", (SHORT, 255, "wire", "ap", True)),
            ("short/signal", (SHORT, 255, "wire", "sta", True)),
            ("short/revisit", (SHORT, 255, "wire", "ap", True, True)),
            ("short/apart", (SHORT, 255, "sweep")),
            ("short/apart-sta", (SHORT, 255, "wire")),
            ("short/apart-reverse", (SHORT, 255, "wire", "ap", True)),
            ("large/loss", (LONG, None, "long", "ap", True)),
            ("large/auto", (LONG, 255, "sweep")),
            ("large/slow", (LONG, 0, "sweep")),
            ("large/auto2", (LONG, 255, "sweep")),
        ]:
            text = (ROOT / (name + ".txt")).read_text()
            print(name, check(text, *args))
            rows = text.splitlines(keepends=True)
            for i, row in enumerate(rows):
                for replacement in ("", row * 2, row + "sta RESET\n"):
                    with self.subTest(name=name, line=i + 1):
                        changed = "".join(rows[:i] + [replacement] + rows[i + 1:])
                        self.assertRaises(ValueError, check, changed, *args)

    def test_reject_incomplete_runs(self):
        for name, args in [
            ("2026-12-20/station", (ELF, 255, "wire")),
            ("2026-12-20/repeat", (ELF, 255, "wire")),
            ("2026-12-20/reverse", (ELF, 255, "wire", "ap")),
            ("cut1", (ELF, 255, "cut")),
            ("paced-final", (ELF, 255, "wire", "sta", True, True)),
            ("first/missed", (FIRST, None, "long")),
            ("large/station", (LONG, None, "long")),
            ("large/station2", (LONG, None, "long")),
            ("large/outage", (LONG, None, "long", "sta", True, True)),
            ("large/down", (LONG, None, "long", "ap")),
            ("large/lower", (LONG, 0, "long", "sta", True)),
            ("large/lower2", (LONG, 0, "long", "ap")),
            ("large/back", (LONG, 255, "long", "sta", True)),
            ("large/sweep", (LONG, None, "sweep")),
            ("short/small-ap", (SHORT, 255, "wire", "ap")),
            ("short/small-last", (SHORT, 255, "wire", "ap")),
            ("short/small-restore", (SHORT, 255, "wire", "sta", True, True)),
            ("short/apart2", (SHORT, 255, "sweep")),
            ("short/apart-ap", (SHORT, 255, "wire", "ap")),
            ("short/apart-loss", (SHORT, 255, "wire", "sta", True)),
            ("short/stable", (SHORT, 255, "wire", "ap")),
            ("short/bench908", (SHORT, 255, "sweep")),
        ]:
            text = (ROOT / (name + ".txt")).read_text()
            with self.subTest(name=name):
                self.assertNotIn("pair idle", text)
                self.assertRaises(ValueError, check, text, *args)

    def test_station_stops(self):
        root = ROOT / "2026-12-20"
        self.assertEqual(check((root / "resume.txt").read_text(), ELF, 255, "resume"),
                         "freq=9080 associated")
        for name, sender, expected in [
                ("station", "sta", "ping seq=13 replies=12 accepted=13"),
                ("repeat", "sta", "ping seq=20 replies=19 accepted=20"),
                ("reverse", "ap", "echo seq=12 stage=2 replies=12 accepted=13")]:
            text = (root / (name + ".txt")).read_text()
            args = (ELF, 255, "station-stop", sender)
            self.assertEqual(check(text, *args), "freq=9080 failed=264 station=" + expected)
            self.assertRaises(ValueError, check, text + "pair idle\n", *args)
            for pattern, value in [
                    ("sta WIRE end error=264", "sta WIRE end error=0"),
                    ("sta WIRE end error=264", "sta WIRE end error=263"),
                    ("sta WIRE end error=264", "ap WIRE end error=264"),
                    (r"WIRE start role=PING run=[0-9a-f]+", "WIRE start role=PING run=00000000"),
                    ("accepted seq=13 try=1", "accepted seq=13 try=2"),
                    (r"reply seq=12 us=\d+", "reply seq=12 us=1000001"),
                    ("wait stage=2", "wait stage=1") if sender == "ap" else
                    ("echoed seq=13", "echoed seq=12")]:
                edited = re.sub(pattern, value, text, count=1)
                with self.subTest(name=name, edit=value):
                    self.assertNotEqual(edited, text)
                    self.assertRaises(ValueError, check, edited, *args)

    def test_cut_evidence(self):
        text = (ROOT / "cut2.txt").read_text()
        for pattern, value in [
                (r"ap_offline us=\d+", "ap_offline us=1000000"),
                (r"received seq=1 bytes=24 us=\d+", "received seq=1 bytes=24 us=990000"),
                ("WIRE end error=264", "WIRE end error=0"),
                ("WIRE end error=264", "WIRE end error=263"),
                (r"cut stopped us=\d+", "cut stopped us=2000000"),
                ("pair disconnected", "pair connected freq=9160")]:
            edited = re.sub(pattern, value, text, count=1)
            self.assertNotEqual(edited, text)
            self.assertRaises(ValueError, check, edited, ELF, 255, "cut")

    def test_weaker_fault_injection(self):
        # The very first firmware withheld 7 only and never advanced its
        # receive state on that drop. It cannot prove replay of a lost reply.
        text = (ROOT / "first/partial-faults.txt").read_text()
        self.assertIn("pair idle", text)
        self.assertEqual(text.count("WIRE request seq=7 "), 2)
        self.assertNotIn("WIRE drop seq=20", text)
        self.assertRaises(ValueError, check, text, FIRST, None, "long", "ap", True)

    def test_boundary_sweep(self):
        for position, losses in (("near", 7), ("farther", 4)):
            lines = iter((ROOT / f"short/{position}.log").read_text().splitlines())
            self.assertEqual(next(lines), "ELF match & relay on both")
            missed = 0
            for cycle in range(16):
                for direction in ("AB", "BA"):
                    for size in (64, 96, 127, 128, 129, 144):
                        tag = "var" if cycle % 2 else "ctrl"
                        prefix = f"{direction}{tag} {size} "
                        line = next(lines)
                        if line == prefix + "0 False hdr 0 err 0":
                            missed += 1
                        else:
                            length = len(f"+RXDATA:{size}\r\n") + size
                            self.assertEqual(line, prefix + f"{length} True hdr 2 err 0")
            self.assertEqual(missed, losses)
            self.assertIsNone(next(lines, None))

    def test_evidence(self):
        text = (ROOT / "short/small-loss.txt").read_text()
        for pattern, value in [
                (r"retry seq=7 us=\d+", "retry seq=7 us=990000"),
                (r"reply seq=7 us=\d+", "reply seq=7 us=1020000"),
                ("repeat seq=20", "request seq=20"), ("ignored seq=11", "ignored seq=6"),
                ("end error=0", "end error=263"), ("role=DROP", "role=ECHO"),
                ("stale seq=6", "stale seq=1"), ("key=WPA-PSK", "key=NONE"),
                ("bytes=48", "bytes=49"), ("mcs=255", "mcs=0")]:
            edited = re.sub(pattern, value, text, count=1)
            self.assertNotEqual(edited, text)
            self.assertRaises(ValueError, check, edited, SHORT, 255, "wire", "sta", True)
        self.assertRaises(ValueError, check, text, LONG, 255, "wire", "sta", True)


class Setup(unittest.TestCase):
    def test_prepare(self):
        for failure in ("", "existing", "power", "key", "channels"):
            config = {role: {"SSID": "existing" if failure == "existing" else "", "MODE": "sta",
                             "VERSION=?": "v1.6.4.3-28977, app:0", "KEYMGMT": "WPA-PSK",
                             "CHAN_LIST": "" if failure == "channels" else "9080,9160,9240",
                             "BSS_BW": "2MHz"} for role in ("ap", "sta")}
            writes = []

            def read(port, cmd, _pattern):
                return config[port][cmd.removesuffix("?") if not cmd.endswith("=?") else cmd]

            def write(port, key, value):
                writes.append(key)
                if failure == "key" and port == "sta" and key == "PSK":
                    raise RuntimeError("Modem rejected key")
                config[port][key] = value

            def validate(ports):
                if failure == "power":
                    raise RuntimeError("Wrong power")
                for p in ports:
                    self.assertEqual(config[p]["TXPOWER"], "6")

            output = io.StringIO()
            with self.subTest(failure=failure), redirect_stdout(output), patch("configure.query", read), \
                    patch("configure.set_value", write), patch("configure.profile", validate), \
                    patch("configure.confirm") as confirm:
                ports = {"ap": "ap", "sta": "sta"}
                if failure:
                    self.assertRaises(RuntimeError, configure.configure, ports, "new")
                    self.assertNotIn("MODE", writes)
                    self.assertNotIn("SSID", writes)
                    if failure in ("existing", "channels"):
                        self.assertEqual(writes, [])
                    confirm.assert_not_called()
                else:
                    configure.configure(ports, "new")
                    confirm.assert_called_once()
                    self.assertEqual(writes[-5:], ["PSK", "PSK", "SSID", "SSID", "MODE"])
                    for key in ("PSK", "SSID"):
                        self.assertTrue(config["ap"][key])
                        self.assertEqual(config["ap"][key], config["sta"][key])
                        self.assertNotIn(config["ap"][key], output.getvalue())


if __name__ == "__main__":
    unittest.main()
