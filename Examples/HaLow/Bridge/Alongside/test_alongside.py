"""Test both incomplete consoles and the conservative overlap criterion."""
import json
import unittest

from verify import HALOW, REPLIES, RESULTS, timing, verify, wire


ELF = json.loads((HALOW / "Uart/results/image.json").read_bytes())["elf"]


class Alongside(unittest.TestCase):
    def test_recorded_results(self):
        self.assertEqual(list(verify()), [
            "pre-sta replies=5 stopped=ap error=264",
            "pre-ap replies=0 stopped=ap error=263",
            "busy-sta replies=0 stopped=sta error=263 frames=309 commands=400 "
            "command_p95_us=484173 first_ack_us=3176344 usb_start_us=3176416 usb_exit_us=14095591",
            "busy-ap replies=0 stopped=ap error=263 frames=305 commands=400 "
            "command_p95_us=517912 first_ack_us=3671247 usb_start_us=3671566 usb_exit_us=13395461",
            "post-ap replies=4 stopped=ap error=263",
            "post-sta replies=12 stopped=sta error=263",
        ])

    def test_no_missing_or_duplicate_observations(self):
        for name in REPLIES:
            path = RESULTS / f"{name}.json"
            trace = json.loads(path.read_bytes()) if path.exists() else None
            for suffix, check, context in [(".txt", wire, ELF), ("-events.txt", timing, trace)]:
                rows = (RESULTS / (name + suffix)).read_text().splitlines(keepends=True)
                for i, row in enumerate(rows):
                    for count in (0, 2):
                        changed = "".join(rows[:i] + [row] * count + rows[i+1:])
                        with self.subTest(name=name, row=row, count=count), self.assertRaises(ValueError):
                            check(changed, name, context)

    def test_retry_and_stop(self):
        raw = (RESULTS / "busy-sta.txt").read_text()
        for old, new in (("1000498", "999999"), ("repeat", "request"), ("try=2", "try=1"),
                         ("echoed seq=1", "echoed seq=2"), ("error=263", "error=0"),
                         ("sta WIRE end", "ap WIRE end"), ("faults=0", "faults=1")):
            with self.assertRaises(ValueError):
                wire(raw.replace(old, new), "busy-sta", ELF)
        # Each console must preserve its own order, even when a request
        # reaches the USB reader before the sender's accepted row.
        prefix = (RESULTS / "pre-sta.txt").read_text()
        wire(prefix, "pre-sta", ELF)
        with self.assertRaises(ValueError):
            wire(prefix.replace("reply seq=5", "reply seq=4"), "pre-sta", ELF)

    def test_load_and_timing(self):
        trace = json.loads((RESULTS / "busy-ap.json").read_bytes())
        events = (RESULTS / "busy-ap-events.txt").read_text()
        self.assertEqual(events.splitlines()[0], "122 video launch")
        # A tie with the earliest possible final command is insufficient.
        timing(events.replace("13395583", "19975121"), "busy-ap", trace)
        for old, new in (("13395583", "19975122"), ("3671369", "3671688"), ("3671369", "123"),
                         ("24698824", "20000000"), ("status=1", "status=0"), ("ping=ap", "ping=sta")):
            with self.assertRaises(ValueError):
                timing(events.replace(old, new), "busy-ap", trace)
        for key, wrong in [("credits", 1), ("seconds", 10), ("network", "loopback"), ("path", "split")]:
            with self.assertRaises(ValueError):
                timing(events, "busy-ap", dict(trace, **{key: wrong}))
        trace["commands"].pop()
        with self.assertRaises(ValueError):
            timing(events, "busy-ap", trace)


if __name__ == "__main__":
    unittest.main()
