"""Exercise the real SQLite receiver using the sender's single-owner wire contract."""

from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import exercise
from replay import Trace


BOOT = "0123456789abcdef"


def reading(seq):
    return dict(seq=str(seq), ppm=str(500 + seq), temp_mc="23400", rh_milli="41000",
                time_ms=str(seq * 4900))


class Sender:
    """Complete each batch immediately. A lost ACK can occur on either side of removal."""

    def __init__(self, path):
        self.path = path
        self.boot = BOOT
        self.first = self.count = self.offered = self.error = self.dropped = 0
        self.queue = []
        self.lost = None
        self.acks = []
        self.plan = None

    def status(self, name):
        if name == "INFO":
            return {"boot": self.boot}
        assert name == "PROGRESS"
        return dict(first=str(self.first), requested=str(self.count), offered=str(self.offered),
                    pending=str(len(self.queue)), dropped=str(self.dropped), running="0", error=str(self.error))

    def ask(self, command):
        assert command == "READ"
        if not self.queue:
            return "EMPTY"
        return "ITEM " + " ".join(f"{k}={v}" for k, v in self.queue[0].items())

    def expect(self, command, expected):
        verb, value = command.split()
        seq = int(value)
        if verb == "START":
            assert expected == "STARTED" and not self.queue
            self.first = self.first + self.offered or 1
            self.count = seq
            self.offered, self.error, skipped = self.plan or (seq, 0, ())
            self.dropped = len(skipped)
            self.queue = [reading(i) for i in range(self.first, self.first + self.offered) if i not in skipped]
            return
        assert verb == "ACK" and expected == "REMOVED" and self.queue[0]["seq"] == value
        # A second connection must see the exact committed payload before ACK.
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT ppm,temp_mc,rh_milli,time_ms FROM samples WHERE boot=? AND seq=?",
                             (self.boot, seq)).fetchone()
            assert row == exercise.payload(self.queue[0])
        self.acks.append(seq)
        if self.lost == ("before", seq):
            raise ConnectionError("ACK lost")
        self.queue.pop(0)
        if self.lost == ("after", seq):
            raise ConnectionError("ACK response lost")


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "record.sqlite"
        self.sender = Sender(self.path)

    def run_client(self, *, acquire=None, start=None, resume=False, expected_boot=BOOT):
        args = SimpleNamespace(host="fixture", db=self.path, expected_boot=expected_boot, start=start,
                               acquire=acquire, resume=resume, pause_ms=0, expect_gaps=False)
        with patch.object(exercise, "Client") as client, patch.object(exercise, "latest", return_value="snapshot"):
            client.return_value.__enter__.return_value = self.sender
            with redirect_stdout(StringIO()) as out:
                exercise.run(args, self.path)
            return out.getvalue()

    def attempts(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT first_seq,requested,offered,stored,dropped,error
                                 FROM attempts ORDER BY id""").fetchall()

    def test_recorded_host_outage(self):
        trace = Trace(Path(__file__).with_name("results-recovery-host.txt"))
        boot = "3463c0b6bd6fa204"
        trace.expect(f"START first=1 count=8 boot={boot}")
        trace.expect("ITEM seq=1 ppm=500 temp_mc=25003 rh_milli=37002 time_ms=5715")
        trace.expect("COMMIT seq=1 result=inserted")
        trace.expect("SAMPLER step=read error=264")
        trace.expect("SAMPLER step=stop error=264")
        trace.expect("EXIT sensor_trial.py code=1")
        snapshot = f"SAMPLE boot={boot} seq=3 ppm=502 temp_mc=25003 rh_milli=37002"
        result = dict(first="1", requested="8", offered="3", pending="3", dropped="0",
                      running="0", error="264")
        trace.expect(f"{snapshot} age_ms=4759 error=264 {result}")
        trace.expect("HISTORY first=1 count=3 stored=3 gaps=0 first_gaps=[]")
        trace.expect("Sensor error 264 after 3 of 8 readings. Stored 3, dropped 0, unproduced 5.")
        trace.expect("EXIT exercise.py code=1")
        result["pending"] = "0"
        trace.expect(f"{snapshot} age_ms=4850 error=264 {result}")
        trace.expect("HISTORY first=4 count=2 stored=2 gaps=0 first_gaps=[]")
        trace.expect("PASS")
        trace.expect("EXIT exercise.py code=0")
        trace.finish()

    def test_two_disconnects_including_a_committed_head(self):
        self.sender.plan = (3, 264, ())
        self.sender.lost = ("before", 1)
        with self.assertRaises(ConnectionError):
            self.run_client(acquire=8)
        self.assertEqual(self.attempts(), [(1, 8, None, 1, None, None)])
        self.sender.lost = ("after", 2)
        with self.assertRaises(ConnectionError):
            self.run_client(resume=True)
        self.assertEqual(self.attempts(), [(1, 8, 3, 2, 0, 264)])
        with self.assertRaisesRegex(SystemExit, "Sensor error 264.*Stored 3"):
            self.run_client(resume=True, expected_boot=None)
        self.assertEqual(self.sender.acks, [1, 1, 2, 3])
        self.assertEqual(self.attempts(), [(1, 8, 3, 3, 0, 264)])
        self.sender.plan = None
        self.run_client(acquire=2)
        self.assertEqual(self.attempts()[-1], (4, 2, 2, 2, 0, 0))

    def test_failed_attempts_have_distinct_ids_even_when_no_sample_was_produced(self):
        self.sender.plan = (0, 263, ())
        for _ in range(3):
            with self.assertRaisesRegex(SystemExit, "263.*Stored 0, dropped 0, unproduced 4"):
                self.run_client(acquire=4)
        with self.assertRaisesRegex(SystemExit, "Sensor error 263"):
            self.run_client(resume=True)
        self.assertEqual(self.attempts(), [(1, 4, 0, 0, 0, 263)] * 3)
        self.sender.plan = None
        self.run_client(acquire=1)
        self.assertEqual(self.attempts()[-1], (1, 1, 1, 1, 0, 0))

    def test_foreign_failed_batch_with_no_samples(self):
        self.sender.plan = (0, 264, ())
        self.sender.expect("START 2", "STARTED")
        with self.assertRaisesRegex(RuntimeError, "Unknown boot"):
            self.run_client(resume=True, expected_boot=None)
        with self.assertRaisesRegex(SystemExit, "264.*Stored 0"):
            self.run_client(resume=True)
        self.assertEqual(self.attempts(), [(1, 2, 0, 0, 0, 264)])

    def test_foreign_failed_batch_has_drops_and_unproduced_measurements(self):
        self.sender.plan = (5, 263, (3, 4))
        self.sender.expect("START 8", "STARTED")
        exercise.commit(self.path, BOOT, reading(1))
        with self.assertRaisesRegex(SystemExit, "Stored 3, dropped 2, unproduced 3"):
            self.run_client(resume=True, expected_boot=None)
        self.assertEqual(self.sender.acks, [1, 2, 5])
        self.assertEqual(self.attempts(), [(1, 8, 5, 3, 2, 263)])

    def test_missing_prefix_is_not_hidden_by_committed_head(self):
        self.sender.expect("START 3", "STARTED")
        self.sender.queue.pop(0)
        exercise.commit(self.path, BOOT, reading(2))
        with self.assertRaisesRegex(RuntimeError, "missing acknowledged"):
            self.run_client(resume=True)
        self.assertEqual(self.sender.acks, [])

    def test_conflicting_timestamp_is_not_acknowledged(self):
        self.sender.expect("START 2", "STARTED")
        exercise.commit(self.path, BOOT, dict(reading(1), time_ms="100"))
        with self.assertRaisesRegex(RuntimeError, "conflicts"):
            self.run_client(resume=True)
        self.assertEqual(self.sender.acks, [])

    def test_reset_cannot_complete_previous_boot(self):
        self.run_client(start=3)
        self.sender.boot = "fedcba9876543210"
        with self.assertRaisesRegex(RuntimeError, "board restarted"):
            self.run_client(resume=True)
        with self.assertRaisesRegex(RuntimeError, "Unknown boot"):
            self.run_client(resume=True, expected_boot=None)
        self.assertEqual(self.attempts(), [(1, 3, 3, 0, 0, 0)])
        self.assertEqual(self.sender.acks, [])

    def test_acknowledged_gap_and_pending_head(self):
        self.sender.plan = (6, 0, (3, 4))
        self.sender.lost = ("before", 6)
        with self.assertRaises(ConnectionError):
            self.run_client(acquire=6)
        self.sender.lost = None
        self.assertIn("stored=4 gaps=2 first_gaps=[3, 4]", self.run_client(resume=True))
        self.assertEqual(self.attempts(), [(1, 6, 6, 4, 2, 0)])

    def test_unobserved_terminal_status_is_saved_before_next_start(self):
        self.sender.plan = (2, 264, ())
        self.sender.lost = ("after", 2)
        with self.assertRaises(ConnectionError):
            self.run_client(acquire=4)
        self.assertEqual(self.attempts(), [(1, 4, None, 2, None, None)])
        self.sender.plan = None
        self.sender.lost = None
        self.run_client(acquire=1)
        self.assertEqual(self.attempts(), [(1, 4, 2, 2, 0, 264), (3, 1, 1, 1, 0, 0)])

    def test_cleanup_failure_with_all_readings(self):
        self.sender.plan = (3, 264, ())
        with self.assertRaisesRegex(SystemExit, "264.*Stored 3, dropped 0, unproduced 0"):
            self.run_client(acquire=3)
        self.assertEqual(self.attempts(), [(1, 3, 3, 3, 0, 264)])

    def test_out_of_range_reading_stays_pending(self):
        self.run_client(start=2)
        self.sender.queue[0] = reading(3)
        with self.assertRaises(RuntimeError):
            self.run_client(resume=True)
        self.assertEqual(self.sender.acks, [])
        self.assertEqual(self.attempts(), [(1, 2, 2, 0, 0, 0)])


if __name__ == "__main__":
    unittest.main()
