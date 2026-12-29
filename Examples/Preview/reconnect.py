"""Issue one USB DROP on the Sense after 'ready'. Reopen the preview on transport loss."""
import argparse
import http.client
import io
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path

from trial import Trial, Viewer, exercise, ms
from replay import by, check, collapsed, one, pairwise, read


def follow(test, recorder, last):
    deadline = ms() + 55_000
    ready = False
    while ms() < deadline:
        try:
            with Viewer(test.host, timeout=1) as viewer:
                test.log("opened")
                while ms() < deadline:
                    test.frame(viewer, "primary")
                    status = test.call("status")
                    if not ready:
                        test.log("ready")
                        ready = True
                    if recorder.done() and status["sample"] == last:
                        return
                    time.sleep(.15)
        except (OSError, EOFError, http.client.HTTPException) as error:
            test.log("lost", reason=type(error).__name__)
            time.sleep(.25)
    raise TimeoutError("preview recovery")


def run(test, sender, db):
    exercise.prepare(db)
    test.phase = "link"
    with exercise.Client(sender) as client, ThreadPoolExecutor(max_workers=1) as pool:
        before = test.slots(0, 0)
        info = client.status("INFO")
        check(info["source"] == "scd4x", "wrong sender")
        boot = info["boot"]
        test.call("watch", "?" + boot[-8:])
        test.wait(lambda r: r["subs"] > before["subs"], 15)
        prev = exercise.Progress.parse(client.status("PROGRESS"))
        attempt, first = exercise.start(client, db, boot, prev, 5)
        test.log("batch", first=first)
        with redirect_stdout(io.StringIO()):
            recorder = pool.submit(exercise.drain, client, db, boot, 5, 86, first=first, attempt=attempt)
            try:
                follow(test, recorder, first + 4)
            finally:
                gaps = recorder.result()
        test.log("stored", gaps=gaps, **vars(exercise.Progress.parse(client.status("PROGRESS"))))
    test.slots(0, 0)
    test.call("stop")
    test.wait(lambda r: r["sample"] == 0)
    test.log("done")


def verify(rows):
    check([r["i"] for r in rows] == list(range(1, 1 + len(rows))) and rows[-1]["event"] == "done", "run")
    status = by(rows, event="status")
    check(all(a["t"] <= b["t"] for a, b in pairwise(rows)) and
          all(a["ms"] < b["ms"] and a["seq"] <= b["seq"] and a["subs"] <= b["subs"]
              for a, b in pairwise(status)), "time or counter reset")
    first = one(rows, "batch")["first"]
    saved = one(rows, "stored")
    check(saved["first"] == first and saved["requested"] == saved["offered"] == 5 and
          not any(saved[k] for k in ("gaps", "dropped", "running", "pending", "error")), "storage")
    check(len({r["boot"] for r in status}) == 1 and all(r["acquired"] == r["returned"] == r["seq"]
          and not (r["camera_errors"] or r["drops"]) for r in status), "camera or BLE")
    check(status[-1]["subs"] - status[0]["subs"] == 1 and
          status[-1]["notifications"] - status[0]["notifications"] >= 5 and
          status[-1]["sample"] == status[-1]["connected"] == 0, "subscriptions")
    check(collapsed(r["sample"] for r in status if r["sample"] >= first) == list(range(first, first + 5)),
          "missing BLE sample")
    lost = by(rows, event="lost")
    check(lost and one(rows, "ready")["i"] < lost[0]["i"], "missing interruption")
    frames = by(rows, result="jpeg")
    check(all(0 <= r["age_ms"] <= 500 and 0 < r["bytes"] <= 65536 for r in frames), "frame bounds")
    previous = [r for r in frames if r["i"] < lost[0]["i"]]
    following = [r for r in frames if r["i"] > lost[-1]["i"]]
    check(previous and following, "missing preview on one side of gap")
    before, after = previous[-1], following[0]
    check(any(lost[-1]["i"] < r["i"] < after["i"] for r in by(rows, event="opened"))
          and after["seq"] > before["seq"] and after["age_ms"] <= 500, "fresh preview")
    print("Reopened after", len(lost), "failed attempts. Frame gap", after["t"] - before["t"],
          "ms, sequence delta", after["seq"] - before["seq"], "copy age", after["age_ms"], "ms.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sense", nargs="?")
    parser.add_argument("sender", nargs="?")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        verify(read(args.replay))
    elif args.sense and args.sender and args.db:
        run(Trial(args.sense, False), args.sender, args.db)
    else:
        parser.error("provide SENSE SENDER --db PATH or --replay TRACE")
