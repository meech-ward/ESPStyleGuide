"""A PASS marker alone cannot validate reconnection or sensor identity."""
from hashlib import sha256
import re
import unittest

from replay import HERE, check
import replay_stop
import stop_trial


class Captures(unittest.TestCase):
    def test_original_capture_bytes(self):
        # Kept separate so every mutation test exercises the log parser.
        digests = {
            "pair1": "d301dd629986728826c77bc3bbe99bd23f698857521adaeb64fd1e11ec5138a1",
            "pair2": "092adb609a3361b40fb8f4a173bc6d64862e6a576a6d92c8f46619057103a98c",
            "restart1": "5f1c8426990882640a274fad045bf288dcae8f904b1e3562f1288527a6c01a30",
            "restart2": "b09496f717ba4a62e1402464e04999da40ade9ca1a91bb2fea47b075006943b5",
            "link-stop": "747abc34f0282e7a6a661f7c1d121839ee27048f6144dd88fd2770b15bb401ea",
        }
        for name, expected in digests.items():
            with self.subTest(capture=name):
                self.assertEqual(sha256((HERE / f"results/{name}.txt").read_bytes()).hexdigest(), expected)

    def test_damage(self):
        text = (HERE / "results/pair2.txt").read_text()
        for old, new in [
            ("SUBSCRIBED attempt=2", "SUBSCRIBED attempt=1"),
            ("transport=notify state=LIVE", "transport=notify state=STALE"),
            ("transport=timer state=STALE", "transport=timer state=LIVE"),
            ("age_ms=12001", "age_ms=12002"),
            ("8867 >P DROP", "8868 >P DROP"),
            ("74182 P AIR stats", "74183 P AIR stats"),
            ("stack=3584", "stack=3583"),
            ("sample_stack=5116", "sample_stack=5111"),
            ("AIR skip seq=3", "AIR skip seq=2"),
            ("AIR notify seq=5", "AIR notify seq=4"),
            ("AIR read seq=4", "AIR read seq=3"),
            ("seq=10 ppm=941", "seq=10 ppm=942"),
            ("connected=0 subscribed=0 busy=0 seq=10", "connected=1 subscribed=0 busy=0 seq=10"),
            ("drops=0", "drops=1"),
            ("AIR done count=8 offered=8", "AIR done count=8 offered=7"),
            ("END PASS", "END FAIL"),
            ("phase=idle attempts=0", "phase=idle drops=1 attempts=0"),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(ValueError):
                    check(text.replace(old, new, 1))

    def test_each_observation_required_once(self):
        missing = total = 0
        for pair in (1, 2):
            prior = None
            for name in ("pair", "restart"):
                text = (HERE / f"results/{name}{pair}.txt").read_text()
                lines = text.splitlines(keepends=True)
                early = pair == 1 and name == "pair"
                offers, _ = check(text, prior, early=early)
                damaged = []
                for index, line in enumerate(lines):
                    total += 1
                    # Every line is required once, including a retry with no following link.
                    for action, replacement in (("delete", ""), ("repeat", line + line)):
                        with self.subTest(pair=pair, name=name, index=index, edit=action):
                            changed = lines[:index] + [replacement] + lines[index + 1:]
                            with self.assertRaises(ValueError):
                                check("".join(changed), prior, early=early)
                    if any(marker in line for marker in (" C SCAN ", " C RETRY ", " state=OFFLINE ",
                                                         " C WATCH rejected=", " P AIR refused")):
                        missing += 1
                    else:
                        damaged.append(line)
                with self.assertRaises(ValueError):
                    check("".join(damaged), prior, early=early)
                prior = offers
        self.assertEqual((total, missing), (683, 102))

    def test_reordered_and_changed_paths(self):
        text = (HERE / "results/pair2.txt").read_text()
        lines = text.splitlines(keepends=True)
        # Swap the two observations without changing timestamps or totals.
        i = next(i for i, line in enumerate(lines) if "RETRY attempt=2 " in line)
        before, after = [line.split(" ", 1) for line in lines[i:i + 2]]
        lines[i:i + 2] = [before[0] + " " + after[1], after[0] + " " + before[1]]
        with self.assertRaisesRegex(ValueError, "path changed"):
            check("".join(lines))
        for old, new in [("delay_ms=500", "delay_ms=250"), ("reason=531", "reason=534"),
                         ("SCAN attempt=4", "SCAN attempt=5"), ("WATCH rejected=busy", "WATCH name=28d78225")]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaisesRegex(ValueError, "path changed"):
                    check(text.replace(old, new, 1))

    def test_stop_trial_continues_recovery(self):
        prior = HERE.parent / "Control/Wifi/Recovery/Run2"
        sense = (prior / "sense.txt").read_text().splitlines()
        sender = (prior / "sender.txt").read_text().splitlines()
        self.assertEqual(sense[0], f"FLASH verified elf={replay_stop.ELF}")
        self.assertEqual(sender[-1], f"BLE advertise name={replay_stop.NAME} status=0")
        self.assertIn(f"transport=read state=STALE {replay_stop.PAYLOAD} ", sense[-3])
        self.assertTrue(sense[-1].startswith("STOPPED "))
        self.assertEqual(sense[-1].split(" ", 1)[1],
                         replay_stop.TRACE.read_text().splitlines()[2].split(" ", 3)[3])

    def test_live_trial_against_usb_capture(self):
        rows = iter(replay_stop.TRACE.read_text().splitlines())

        def expect(role, line):
            self.assertEqual(next(rows).split(" ", 1)[1], f"{role} {line}")

        def receive(pattern):
            while True:
                _, role, line = next(rows).split(" ", 2)
                self.assertEqual(role, "C")
                if re.match(pattern, line):
                    return line

        stop_trial.exercise(lambda line: expect(">C", line), receive, lambda line: expect("TEST", line),
                            replay_stop.NAME, 15, replay_stop.ELF)
        self.assertIsNone(next(rows, None))

    def test_every_stop_trial_line_required_once(self):
        lines = replay_stop.TRACE.read_text().splitlines(keepends=True)
        self.assertEqual(len(lines), 471)
        for index, line in enumerate(lines):
            for action, replacement in (("delete", ""), ("repeat", line + line)):
                with self.subTest(index=index, edit=action):
                    changed = lines[:index] + [replacement] + lines[index + 1:]
                    with self.assertRaises(ValueError):
                        replay_stop.check("".join(changed))

    def test_cancellation_claims(self):
        text = replay_stop.TRACE.read_text()
        for old, new in [
            (replay_stop.ELF, "0" * 64),
            ("phase=link attempts=2", "phase=scan attempts=2"),
            ("87 >C STOP", "88 >C STOP"),
            ("STOPPED phase=idle attempts=2 links=1", "STOPPED phase=idle attempts=2 links=2"),
            ("STOP_CHECK phase=link hit=1", "STOP_CHECK phase=link hit=0"),
            ("CONNECTED attempt=3", "CONNECTED attempt=2"),
            ("SUBSCRIBED attempt=3", "SUBSCRIBED attempt=2"),
            ("transport=read state=STALE", "transport=read state=LIVE"),
            ("seq=5 ppm=1048", "seq=4 ppm=1048"),
            ("age_ms=43739", "age_ms=43122"),
            ("9731 C AIR", "9730 C AIR"),
            ("attempt=3 reason=534", "attempt=3 reason=531"),
            ("drops=0", "drops=1"),
            ("stack=3472", "stack=3471"),
            ("PASS trials=15", "PASS trials=14"),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(ValueError):
                    replay_stop.check(text.replace(old, new, 1))

    def test_stop_and_restart(self):
        first = (HERE / "results/pair1.txt").read_text()
        with self.assertRaisesRegex(ValueError, "Peer state"):
            check(first)
        prior, _ = check(first, early=True)
        reset = (HERE / "results/restart1.txt").read_text()
        for damaged in (reset.replace(">P RESET", ">P DROP"),
                        reset.replace("state=WAITING", "state=LIVE"),
                        reset.replace("9a4da4a7", "2393ddf4")):
            with self.assertRaises(ValueError):
                check(damaged, prior)


if __name__ == "__main__":
    unittest.main()
