"""Two real boards, one controller. Keep only timing, counters and sequence numbers."""
import argparse
import http.client
import io
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from threading import Event, Lock

from viewer import Viewer

sys.path.append(str(Path(__file__).resolve().parents[1] / "Control" / "Wifi"))
import exercise


def ms():
    return time.monotonic_ns() // 1_000_000


class Trial:
    def __init__(self, host, per_viewer):
        self.per_viewer = per_viewer
        self.host = host
        self.start = ms()
        self.count = 0
        self.lock = Lock()
        self.done = Event()
        self.output = sys.stdout
        self.phase = "init"

    def log(self, event, **fields):
        with self.lock:
            self.count += 1
            row = dict(i=self.count, t=ms() - self.start, phase=self.phase, event=event, **fields)
            print(json.dumps(row, separators=(",", ":")), file=self.output, flush=True)

    def call(self, op, tag=""):
        read = op == "status"
        start = ms()
        with closing(http.client.HTTPConnection(self.host, 8130, timeout=4)) as conn:
            conn.request("GET" if read else "POST", "/" + op + tag)
            with conn.getresponse() as response:
                exercise.require(response.status == 200, op)
                data = response.read()
        if read:
            result = json.loads(data)
            self.log(op, dt=ms() - start, **result)
            return result
        exercise.require(data == b"REQUESTED", op)
        self.log(op, dt=ms() - start)

    def wait(self, condition, timeout=5):
        end = ms() + timeout * 1000
        while True:
            row = self.call("status")
            if condition(row):
                return row
            if ms() > end:
                raise TimeoutError(self.phase)
            time.sleep(.25)

    def slots(self, connected, active):
        return self.wait(lambda row: (row["connected"], row["active"]) == (connected, active))

    def hold(self, seconds, second=None):
        end = ms() + seconds * 1000
        while True:
            start = ms()
            if second:
                self.frame(second, "second")
            self.call("status")
            if ms() >= end:
                return
            time.sleep(max(0, min(end - ms(), start + 400 - ms()) / 1000))

    def frame(self, viewer, who, expected="jpeg"):
        start = ms()
        frame = viewer.next()
        result = frame if isinstance(frame, str) else "jpeg"
        self.log("reply", dt=ms() - start, who=who, result=result,
                 **(frame if isinstance(frame, dict) else {}))
        exercise.require(result == expected, (who, result, expected))

    def primary(self):
        with Viewer(self.host) as viewer:
            while not self.done.is_set():
                start = ms()
                self.frame(viewer, "primary")
                self.done.wait(max(0, start + 125 - ms()) / 1000)

    def fourth(self):
        start = ms()
        self.log("fourth")
        try:
            with Viewer(self.host, timeout=1):
                raise RuntimeError("fourth client admitted")
        except (OSError, EOFError) as exc:
            self.log("unavailable", reason=type(exc).__name__, dt=ms() - start)

    def overload(self, pool):
        self.phase = "pair"
        with Viewer(self.host) as peer:
            self.hold(5, peer)
            self.phase = "full"
            with Viewer(self.host) as spare:
                self.frame(spare, "third", "BUSY")
                self.slots(3, 2)
                fourth = pool.submit(self.fourth)
                self.hold(1.4, peer)
                fourth.result()
                self.frame(spare, "third", "BUSY")
                self.slots(3, 2)
                peer.close()
                self.slots(2, 1)
                self.frame(spare, "third")
                self.slots(2, 2)
        self.slots(1, 1)
        self.phase = "denial"
        self.call("fail")
        with Viewer(self.host) as peer:
            if self.per_viewer:
                self.frame(peer, "second", "NO_MEMORY")
                self.slots(2, 1)
            else:
                self.frame(peer, "second")
                self.slots(2, 2)
            self.hold(1)
            self.frame(peer, "second")
            self.slots(2, 2)
        self.slots(1, 1)
        self.phase = "idle"
        with Viewer(self.host) as peer:
            self.frame(peer, "idle")
            before = self.slots(2, 2)
            self.wait(lambda r: r["expired"] > before["expired"] and r["connected"] == 1, 9)
        self.slots(1, 1)
        for _ in range(3):
            self.phase = "stall"
            before = self.slots(1, 1)
            with Viewer(self.host, receive_buffer=2048) as slow:
                self.frame(slow, "slow")
                self.slots(2, 2)
                for _ in range(10):
                    slow.request()
                self.log("unread", credits=10)
                self.wait(lambda r: r["send_errors"] > before["send_errors"] and r["active"] == 1, 5)
                self.hold(1)
            self.slots(1, 1)
        self.phase = "churn"
        for _ in range(16):
            with Viewer(self.host) as peer:
                self.frame(peer, "new")
                self.slots(2, 2)
            self.slots(1, 1)
        self.phase = "recovery"
        self.hold(5)

    def run(self, sender, db):
        exercise.prepare(db)
        with exercise.Client(sender) as client:
            info = client.status("INFO")
            exercise.require(info["source"] == "scd4x", "Expected the sensor build")
            boot = info["boot"]
        self.call("stop")
        self.wait(lambda r: r["sample"] == r["connected"] == 0)
        with ThreadPoolExecutor(max_workers=3) as pool:
            viewer = pool.submit(self.primary)
            try:
                self.slots(1, 1)
                self.phase = "solo"
                self.hold(5)
                self.phase = "watch"
                before = self.call("status")
                self.call("watch", "?" + boot[-8:])
                self.wait(lambda r: r["subs"] > before["subs"], 18)
                with exercise.Client(sender) as client:
                    exercise.require(client.status("INFO")["boot"] == boot, "Publisher restarted")
                    prev = exercise.Progress.parse(client.status("PROGRESS"))
                    count = 10
                    attempt, first = exercise.start(client, db, boot, prev, count)
                    self.log("batch", first=first, count=count)
                    with redirect_stdout(io.StringIO()):
                        recorder = pool.submit(exercise.drain, client, db, boot, count, count * 16 + 6,
                                               first=first, attempt=attempt)
                        try:
                            self.phase = "mixed"
                            self.hold(6)
                            self.overload(pool)
                            if not self.per_viewer:
                                # The allocation failure is still armed. Only
                                # the last close should release the buffer.
                                self.done.set()
                                viewer.result()
                                self.phase = "reopen"
                                self.slots(0, 0)
                                with Viewer(self.host) as fresh:
                                    self.frame(fresh, "fresh", "NO_MEMORY")
                                    self.slots(1, 0)
                                    self.hold(1)
                                    self.frame(fresh, "fresh")
                                    self.slots(1, 1)
                                    self.hold(3, fresh)
                                self.slots(0, 0)
                                self.phase = "drain"
                            self.wait(lambda r: recorder.done() and r["sample"] == first + count - 1, 90)
                        finally:
                            recorder.result()
                    progress = exercise.Progress.parse(client.status("PROGRESS"))
                    with closing(sqlite3.connect(db)) as conn:
                        saved = conn.execute("SELECT seq FROM samples WHERE boot=? AND seq>=? AND seq<? "
                                             "ORDER BY seq", (boot, first, first + count)).fetchall()
                    self.log("stored", ids=[row[0] for row in saved], **vars(progress))
            finally:
                self.done.set()
                viewer.result()
        self.phase = "end"
        self.slots(0, 0)
        self.call("stop")
        self.wait(lambda r: r["sample"] == 0)
        self.log("done")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sense")
    parser.add_argument("sender")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--per-viewer", action="store_true", help="Compare the earlier two-buffer build")
    args = parser.parse_args()
    Trial(args.sense, args.per_viewer).run(args.sender, args.db)
