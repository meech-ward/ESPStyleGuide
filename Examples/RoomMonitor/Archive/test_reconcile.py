"""Use actual monitor log output from AppTest with controlled receiver outcomes."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from reconcile import reconcile
from serve import SCHEMA, commit

BOOT = "0fedcba123456789"
ELF = "0" * 64
SOURCE = Path(__file__).resolve().parents[1] / "results/app.txt"


def finish(seq, effect):
    return f"ARCHIVE seq={seq} result={effect} us=0 minimum=0 stack=0"


OBSERVED = dict(longest_interval_ms=13360, ending_at=4, longest_delivery_us=0,
                minimum_sampler_stack=0, minimum_uploader_stack=0, minimum_internal_heap=0)


class RecordedRun(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "receiver.sqlite"
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(SCHEMA)
        # ACK for 2 arrives before the sampler's own log. The receiver
        # committed 4 but its reply was lost. Number 5 never got there.
        prefix, start, body = SOURCE.read_text().rpartition("ROOM boot=")
        self.assertTrue(prefix and start)
        rows = []
        for line in (start + body).splitlines():
            if line.startswith("ROOM seq=2 "):
                rows.append(finish(2, "ack"))
            if line.startswith("API "):
                self.state = json.loads(line.removeprefix("API "))
                continue
            rows.append(line)
            if line.startswith("ROOM seq=4 "):
                rows.append(finish(4, "transport"))
            if line.startswith("ROOM seq=5 "):
                rows.append(finish(5, "refused"))
        self.log = "\n".join(rows)
        for seq, ms in [(2, 10600), (4, 29130)]:
            commit(self.db, (BOOT, seq, ms, 500, 25003, 37002))


class Check(RecordedRun):
    def test_match(self):
        result = reconcile(self.log.splitlines(), self.state, self.db, ELF)
        self.assertEqual(result, dict(boot=BOOT, conversions=5, stored=2, confirmed=1, observed=OBSERVED,
                                     stored_without_ack=[4], unconfirmed_absent=[5],
                                     dropped=dict(no_source=1, full=1), fault_reports_before_last=2))

    def test_diagnostics(self):
        lines = self.log.replace("stack=0 minimum=0", "stack=128 minimum=4096")
        lines = lines.replace("us=0 minimum=0 stack=0", "us=42 minimum=1024 stack=256")
        lines = lines.replace("transport us=42", "transport us=880")
        result = reconcile(lines.splitlines(), self.state, self.db, ELF)
        self.assertEqual(result["observed"], OBSERVED | dict(longest_delivery_us=880,
                         minimum_sampler_stack=128, minimum_uploader_stack=256, minimum_internal_heap=1024))
        first = self.state | dict(sequence=1, sent=0, failed=0, dropped=1, uptime_ms=5700,
                                  age_ms=0, streak=1, revision=1, limit=400)
        observed = reconcile(lines.splitlines(), first, self.db, ELF)["observed"]
        self.assertEqual(observed, dict(longest_interval_ms=None, ending_at=None, longest_delivery_us=None,
                                      minimum_sampler_stack=128, minimum_uploader_stack=None,
                                      minimum_internal_heap=4096))

    def test_capture(self):
        for old, new in [("seq=1 ", "seq=2 "), ("seq=5 ms", "seq=7 ms"), ("seq=3 ms", "x=3 ms"),
                         ("archive=full", "archive=queued"), ("result=refused", "result=ack"),
                         ("ms=29130", "ms=29131"), ("ms=34030", "ms=34031"), ("station=0", "station=1"),
                         ("seq=5 result", "seq=2 result"), ("seq=2 result", "seq=3 result"),
                         ("limit=400", "limit=600"), ("fault=264", "fault=0"),
                         ("limit=450 streak=2", "limit=440 streak=2"), ("streak=2", "streak=1"),
                         ("streak=1", "streak=2")]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                reconcile(self.log.replace(old, new).splitlines(), self.state, self.db, ELF)
        for bad in [dict(sent=3), dict(boot="4"*16), dict(queued=1), dict(age_ms=0),
                    dict(sent=True), dict(limit=401), dict(streak=1), dict(sensor_error=264)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reconcile(self.log.splitlines(), self.state | bad, self.db, ELF)
        with self.assertRaises(ValueError):
            reconcile((self.log + "\n" + self.log).splitlines(), self.state, self.db, ELF)
        with self.assertRaises(ValueError):
            reconcile(self.log.splitlines(), self.state, self.db, "1" * 64)

    def test_later_changes(self):
        later = self.log + "\n" + next(line.replace("seq=5", "seq=6") for line in self.log.splitlines()
                                       if line.startswith("ROOM seq=5 "))
        for update in [dict(sensor_error=263, streak=0), dict(revision=3, limit=800, streak=0)]:
            result = reconcile(later.splitlines(), self.state | update, self.db, ELF)
            self.assertEqual(result["conversions"], 5)
        # Two intervening edits might have restored the same limit.
        changed = self.log.replace("rev=2 limit=450 streak=2 archive=queued",
                                   "rev=4 limit=450 streak=1 archive=queued")
        reconcile(changed.splitlines(), self.state | dict(revision=4, streak=1), self.db, ELF)

    def test_receiver(self):
        for query in ("UPDATE readings SET ppm=501 WHERE sequence=4",
                      "UPDATE readings SET sequence=3 WHERE sequence=4",
                      "DELETE FROM readings WHERE sequence=2"):
            with self.subTest(query=query), TemporaryDirectory() as root:
                copy = Path(root) / "copy.sqlite"
                with closing(sqlite3.connect(self.db)) as source, closing(sqlite3.connect(copy)) as db:
                    source.backup(db)
                    db.execute(query)
                    db.commit()
                with self.assertRaises(ValueError):
                    reconcile(self.log.splitlines(), self.state, copy, ELF)


if __name__ == "__main__":
    unittest.main()
