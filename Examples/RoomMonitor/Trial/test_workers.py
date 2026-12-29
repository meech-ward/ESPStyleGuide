"""Check the recorded retry decisions independently of the input digests."""
import json
from pathlib import Path
import unittest

from export import RETRY
from workers import loaded_drop, worker_summary


def records(name):
    folder = Path(__file__).parent / name
    usb = (folder / "monitor.txt").read_text().splitlines()
    events = (folder / "server.txt").read_text().splitlines()
    prefix = json.loads((folder / "expected.json").read_text())["through_snapshot"]
    return usb, events, prefix


class Workers(unittest.TestCase):
    def test_drop_with_outstanding_work(self):
        monitor, _, _ = records("backlog")
        result = loaded_drop(monitor)
        self.assertEqual(result["outstanding_at_disconnect"], [16, 18, 19, 21])
        self.assertEqual(result["first_ack_after_lease"], 22)
        for name in ("mixed", "steady", "restore"):
            with self.subTest(idle=name), self.assertRaises(ValueError):
                loaded_drop((Path(__file__).parent / name / "monitor.txt").read_text().splitlines())
        with self.assertRaises(ValueError):
            loaded_drop([s for s in monitor if not s.startswith("ARCHIVE seq=16 ")])

    def test_attempts(self):
        monitor, events, prefix = records("always-slow")
        self.assertEqual(worker_summary("always-slow", monitor, events, prefix), prefix["worker"])
        for i, line in enumerate(monitor):
            if (row := RETRY.fullmatch(line)) and int(row[1]) <= prefix["conversions"]:
                with self.subTest(deleted=line), self.assertRaises(ValueError):
                    worker_summary("always-slow", monitor[:i] + monitor[i+1:], events, prefix)
        for old, new in (("waiting=0", "waiting=5"), ("first_us=3550813", "first_us=9999999"),
                         ("first=transport", "first=ack"), ("backoff_us=245681", "backoff_us=0")):
            with self.subTest(change=old), self.assertRaises(ValueError):
                altered = "\n".join(monitor).replace(old, new, 1)
                worker_summary("always-slow", altered.splitlines(), events, prefix)

    def test_wrong_policy(self):
        for name, other in (("always-slow", "empty-slow"), ("empty-busy", "always-busy")):
            monitor, events, prefix = records(name)
            with self.subTest(run=name), self.assertRaisesRegex(ValueError, "retry decision"):
                worker_summary(other, monitor, events, prefix)

    def test_storage_outcome(self):
        for name in ("always-slow", "always-busy", "empty-slow", "empty-busy", "outage", "backlog", "reload"):
            monitor, events, prefix = records(name)
            for i in range(len(events)):
                with self.subTest(run=name, row=i), self.assertRaises(ValueError):
                    worker_summary(name, monitor, events[:i] + events[i+1:], prefix)


if __name__ == "__main__":
    unittest.main()
