"""Exercise the semantic checks independently of the archive checksums."""
import unittest

import reconnect

from replay import RESULTS, by, read, verify


class Replay(unittest.TestCase):
    def test_reconnection(self):
        rows = read(RESULTS / "reconnect.jsonl")
        for target, key, value in [
            (by(rows, event="opened")[-1], "event", "missing"),
            (by(rows, event="status")[-1], "boot", "00000000"),
            (by(rows, event="status")[-1], "subs", 1000),
            (by(rows, event="stored")[0], "gaps", [1]),
            (by(rows, result="jpeg")[-1], "age_ms", 501),
        ]:
            with self.subTest(key=key):
                changed = [dict(r, **{key: value}) if r is target else r for r in rows]
                with self.assertRaises(ValueError):
                    reconnect.verify(changed)

    def test_mutations(self):
        for name in ("separate", "shared", "fast"):
            shared = name != "separate"
            rows = read(RESULTS / f"{name}1.jsonl")
            verify(rows, shared)
            edits = [
                ({"event": "status", "phase": "churn"}, "boot", "00000000"),
                ({"event": "status", "phase": "stall"}, "returned", 0),
                ({"event": "status", "phase": "stall"}, "send_errors", 1000),
                ({"event": "status", "phase": "pair"}, "active", 3),
                ({"event": "status", "phase": "recovery"}, "sample", 123456),
                ({"event": "reply", "who": "primary"}, "age_ms", 501),
                ({"event": "reply", "who": "third"}, "result", "jpeg"),
                ({"event": "reply", "result": "NO_MEMORY"}, "result", "BUSY"),
                ({"event": "stored"}, "ids", []),
                ({"event": "unread"}, "credits", 0),
                ({"event": "status", "phase": "idle"}, "expired", 1000),
            ]
            for search, key, value in edits:
                with self.subTest(name=name, key=key):
                    copy = [r.copy() for r in rows]
                    by(copy, **search)[0][key] = value
                    with self.assertRaises((ValueError, KeyError)):
                        verify(copy, shared)
            with self.assertRaises(ValueError):
                verify(rows[:-1], shared)
            with self.assertRaises(ValueError):
                verify([r for r in rows if r["event"] != "unavailable"], shared)
            with self.assertRaises(ValueError):
                verify(rows, not shared)


if __name__ == "__main__":
    unittest.main()
