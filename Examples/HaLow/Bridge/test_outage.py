"""Exercise the USB outage runner with simulated ports and replay the physical captures."""
from contextlib import redirect_stderr
import io
import json
import re
import sys
import unittest
from unittest.mock import Mock, call, patch

import verify_outage

# Keep the USB host script's import path local to this test module.
with patch.object(sys, "path", sys.path.copy()):
    import outage


AP, STA, ELF = "a" * 16, "b" * 16, "c" * 64
ARGS = [AP, STA, ELF, "--interrupt"]
PORTS = {"ap": "left", "sta": "right"}
WRITES = [call("left", "MODE", "STA"), call("left", "MODE", "AP")]


class Outage(unittest.TestCase):
    def setUp(self):
        self.lab = Mock()
        self.lab.attach.side_effect = self.attach
        self.lab.query.return_value = "sta"
        self.lab.profile.return_value = {"ap": "one", "sta": "two"}
        self.now = 8_000_000_000
        self.lab.time.monotonic_ns.side_effect = lambda: self.now
        self.lab.time.sleep.side_effect = self.advance
        names = ("attach", "profile", "relay", "reset", "confirm", "set_value", "record", "time", "query")
        replace = patch.multiple(outage, **{name: getattr(self.lab, name) for name in names})
        replace.start()
        self.addCleanup(replace.stop)

    def attach(self, tag, stack):
        port = {AP: "left", STA: "right"}[tag]
        stack.callback(self.lab.close, port)
        return port

    def advance(self, seconds):
        self.now += seconds * 1_000_000_000 + 1_999

    def cli(self, args):
        with patch.object(sys, "argv", ["outage.py", *args]), redirect_stderr(io.StringIO()):
            outage.main()

    def test_withdraw_order(self):
        outage.withdraw(PORTS, 18, ELF)
        self.assertEqual(self.lab.mock_calls, [
            call.confirm(PORTS), call.set_value("left", "MODE", "STA"),
            call.confirm(PORTS, False), call.time.monotonic_ns(),
            call.record("offline begin seconds=18"), call.reset(PORTS, ELF),
            call.time.sleep(18), call.relay(PORTS),
            call.confirm(PORTS, False), call.time.monotonic_ns(),
            call.record("offline end us=18000001"), call.set_value("left", "MODE", "AP"),
            call.confirm(PORTS),
        ])

    def test_lead_time(self):
        self.cli(ARGS + ["--lead", "4"])
        self.assertEqual(self.lab.time.sleep.call_args_list, [call(4), call(18)])
        self.lab.record.assert_any_call("traffic begin lead_seconds=4")
        self.lab.record.assert_any_call("withdrawing AP")
        self.assertEqual(self.lab.set_value.call_args_list, WRITES)

    def test_guards_before_open(self):
        for args in ([AP, AP, ELF, "--interrupt"], [AP, STA, "g" * 64, "--interrupt"],
                     [AP, STA, ELF[:-1], "--interrupt"], ARGS + ["--seconds", "0"],
                     ARGS + ["--seconds", "61"], ARGS + ["--lead", "31"], ARGS + ["--lead", "-1"]):
            with self.subTest(args=args):
                self.assertRaises(RuntimeError, self.cli, args)
        with self.assertRaises(SystemExit) as refused:
            self.cli(ARGS[:-1])
        self.assertEqual(refused.exception.code, 2)
        self.lab.attach.assert_not_called()
        self.lab.set_value.assert_not_called()

    def test_limits_and_role_selection(self):
        for args, seconds in (([], 18), (["--seconds", "1"], 1), (["--seconds", "60"], 60)):
            with self.subTest(seconds=seconds):
                self.lab.reset_mock()
                self.cli([STA, AP, ELF, "--interrupt", *args])
                ports = {"ap": "right", "sta": "left"}
                self.assertEqual(self.lab.reset.call_args_list, [call(ports, ELF)] * 3)
                self.assertEqual(self.lab.relay.call_args_list, [call(ports)] * 2)
                self.assertEqual(self.lab.profile.call_args_list, [call(ports)] * 2)
                self.lab.time.sleep.assert_called_once_with(seconds)
                self.assertEqual(self.lab.set_value.call_args_list,
                                 [call("right", "MODE", "STA"), call("right", "MODE", "AP")])
                self.assertEqual(self.lab.mock_calls[-4:], [
                    call.reset(ports, ELF), call.record("pair idle"), call.close("left"), call.close("right"),
                ])

    def test_refuse_to_write_before_preflight(self):
        for method in (self.lab.relay, self.lab.profile, self.lab.confirm):
            with self.subTest(step=method):
                self.lab.reset_mock()
                method.side_effect = RuntimeError("preflight")
                self.assertRaisesRegex(RuntimeError, "preflight", self.cli, ARGS)
                method.side_effect = None
                self.lab.set_value.assert_not_called()
                self.lab.record.assert_not_called()
                self.assert_cleaned_up()

    def assert_cleaned_up(self, resets=2, recover=False):
        expected = [call(PORTS, ELF)] * resets
        if recover:
            expected.insert(-1, call({"ap": "left"}, ELF))
            self.assertEqual(self.lab.relay.call_args_list[-1], call({"ap": "left"}))
            self.lab.query.assert_called_once_with("left", "MODE?", rb"\+MODE:(ap|sta)")
        self.assertEqual(self.lab.reset.call_args_list, expected)
        self.assertEqual(self.lab.close.call_args_list, [call("right"), call("left")])
        self.assertNotIn(call("pair idle"), self.lab.record.call_args_list)

    def test_restore_even_when_going_offline_fails(self):
        # An unacknowledged write may already have changed the radio's role.
        for name, method, before in [
                ("first write", self.lab.set_value, 0), ("disconnect", self.lab.confirm, 1),
                ("hold", self.lab.time.sleep, 0), ("USB reset", self.lab.reset, 1),
                ("relay", self.lab.relay, 1), ("second check", self.lab.confirm, 2),
                ("log", self.lab.record, 1),
                ("restore", self.lab.set_value, 1), ("rejoin", self.lab.confirm, 3)]:
            failure = KeyboardInterrupt if name == "hold" else RuntimeError
            with self.subTest(step=name):
                self.lab.reset_mock()
                original = method.side_effect
                method.side_effect = [None] * before + [failure(name), None, None]
                try:
                    self.assertRaisesRegex(failure, name, self.cli, ARGS)
                finally:
                    method.side_effect = original
                self.assertEqual(self.lab.set_value.call_args_list, WRITES)
                self.assert_cleaned_up(2 if name in ("first write", "disconnect") else 3,
                                       name not in ("log", "restore", "rejoin"))

    def test_avoid_duplicate_role_write(self):
        self.lab.set_value.side_effect = RuntimeError("ack missing")
        self.lab.query.return_value = "ap"
        self.assertRaisesRegex(RuntimeError, "ack missing", self.cli, ARGS)
        self.assertEqual(self.lab.set_value.call_args_list, WRITES[:1])
        self.assert_cleaned_up(2, True)

    def test_failed_recovery_preflight_must_not_write(self):
        self.lab.reset.side_effect = [None, RuntimeError("station absent"), RuntimeError("wrong AP"), None]
        self.assertRaisesRegex(RuntimeError, "wrong AP", self.cli, ARGS)
        self.assertEqual(self.lab.set_value.call_args_list, WRITES[:1])
        self.lab.query.assert_not_called()

    def test_changed_identity(self):
        self.lab.profile.side_effect = [{"ap": "one", "sta": "two"}, {"ap": "two", "sta": "one"}]
        self.assertRaisesRegex(RuntimeError, "identity changed", self.cli, ARGS)
        self.assertEqual(self.lab.set_value.call_args_list, WRITES)
        self.assert_cleaned_up(3)

    def test_second_open_fails(self):
        def attach(tag, stack):
            if tag == STA:
                raise OSError("busy")
            return self.attach(tag, stack)

        self.lab.attach.side_effect = attach
        self.assertRaisesRegex(OSError, "busy", self.cli, ARGS)
        self.lab.close.assert_called_once_with("left")
        self.lab.reset.assert_not_called()
        self.lab.set_value.assert_not_called()

    def test_failed_final_reset_is_not_idle(self):
        self.lab.reset.side_effect = [None, None, RuntimeError("no USB prompt")]
        self.assertRaisesRegex(RuntimeError, "no USB prompt", self.cli, ARGS)
        self.assertEqual(self.lab.set_value.call_args_list, WRITES)
        self.assert_cleaned_up(3)


class Recordings(unittest.TestCase):
    def setUp(self):
        self.elf = json.loads(verify_outage.IMAGE.read_bytes())["elf"]

    def read(self, name):
        return (verify_outage.ARCHIVE / f"{name}.txt").read_bytes().decode("ascii")

    def test_disposition(self):
        summary = verify_outage.verify(verify_outage.ARCHIVE)
        self.assertIn("cut1 isolated, incomplete, no recorded rejoin", summary)
        self.assertIn("separate resume1 associated", summary)
        self.assertEqual(summary.count("rejoined at 908 MHz"), 2)
        for index, elapsed in enumerate((None, 20_012_016, 19_856_835), 1):
            combined = self.read(f"cut{index}-combined")
            wired = self.read(f"cut{index}-wired")
            partial = index == 1
            self.assertEqual(verify_outage.check(combined, wired, self.elf, partial=partial), elapsed)
            self.assertRaises(ValueError, verify_outage.check, combined, wired, self.elf, partial=not partial)

    def test_missing_or_repeated_rows(self):
        for name in ("cut1", "cut2", "cut3", "recovery"):
            if name == "recovery":
                check, options = verify_outage.check_recovery, {}
                inputs = [self.read("held1"), self.read("resume1")]
            else:
                check, options = verify_outage.check, {"partial": name == "cut1"}
                inputs = [self.read(name + "-combined"), self.read(name + "-wired")]
            for side, text in enumerate(inputs):
                lines = text.splitlines(keepends=True)
                for i, row in enumerate(lines):
                    for replacement in ("", row * 2):
                        changed = inputs.copy()
                        changed[side] = "".join(lines[:i] + [replacement] + lines[i + 1:])
                        with self.subTest(name=name, side=side, row=i, copies=bool(replacement)):
                            self.assertRaises(ValueError, check, *changed, self.elf, **options)

    def test_changed_observations(self):
        combined, wired = self.read("cut2-combined"), self.read("cut2-wired")
        for pattern, value in [
                ("freq=9080", "freq=9160"), ("power=6", "power=7"), ("mcs=255", "mcs=0"),
                ("seconds=18", "seconds=17"), (r"end us=[0-9]+", "end us=17999999"),
                ("wired check passed", "wired check failed"), ("pair disconnected", "pair idle"),
                ("pair disconnected\noffline begin seconds=18", "offline begin seconds=18\npair disconnected"),
                (self.elf, "0" * 64)]:
            with self.subTest(pattern=pattern):
                changed = re.sub(pattern, value, combined, count=1)
                self.assertNotEqual(changed, combined)
                self.assertRaises(ValueError, verify_outage.check, changed, wired, self.elf)
        wrong_order = "".join(reversed(wired.splitlines(keepends=True)))
        self.assertRaises(ValueError, verify_outage.check, combined, wrong_order, self.elf)


if __name__ == "__main__":
    unittest.main()
