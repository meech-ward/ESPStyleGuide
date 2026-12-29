"""A lost acknowledgement after a committed synthetic CO₂ sample."""

import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


def store(path, sample):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                device TEXT NOT NULL, boot INTEGER NOT NULL,
                seq INTEGER NOT NULL, ppm INTEGER NOT NULL,
                PRIMARY KEY (device, boot, seq)
            )
        """)
        db.execute("""
            INSERT INTO readings VALUES (?, ?, ?, ?)
            ON CONFLICT (device, boot, seq) DO NOTHING
        """, sample)
        stored = db.execute("""
            SELECT ppm FROM readings WHERE device=? AND boot=? AND seq=?
        """, sample[:3]).fetchone()
    # The transaction has committed and the connection has closed.
    return b"ACK" if stored == (sample[3],) else b"CONFLICT"


def attempt(path, sample, *, lose_reply=False):
    client, receiver = socket.socketpair()
    with client, receiver:
        client.settimeout(1)
        reply = store(path, sample)
        if not lose_reply:
            receiver.sendall(reply)
        receiver.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as stream:
            return stream.read()


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT device, boot, seq, ppm FROM readings").fetchall()


class History(unittest.TestCase):
    def test_retry_after_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite"
            first = ("a", 1, 1, 500)
            self.assertEqual(attempt(path, first, lose_reply=True), b"")
            self.assertEqual(rows(path), [first])
            self.assertEqual(attempt(path, first), b"ACK")
            self.assertEqual(attempt(path, ("a", 1, 1, 501)), b"CONFLICT")
            self.assertEqual(rows(path), [first])

            more = [("a", 1, 2, 500), ("a", 2, 1, 500), ("b", 1, 1, 500)]
            for sample in more:
                self.assertEqual(attempt(path, sample), b"ACK")
            self.assertCountEqual(rows(path), [first, *more])


if __name__ == "__main__":
    unittest.main(verbosity=2)
