"""Reconcile the saved local receiver summaries. These files contain no media."""

from collections import defaultdict
import argparse
from pathlib import Path
from statistics import median

from verify import CASES, require

RUNS = {
    "quick": (["audio", "video", "both"], 1),
    "suite": (list(CASES), 1),
    "stall3": (["four", "pause", "long"], 3),
    "both5": (["both"], 5),
}


def fields(line):
    return {k: int(v) for k, v in (word.split("=", 1) for word in line.split() if "=" in word)}


def check_sender(case, end):
    mode, _ = CASES[case]
    windows = 2 if mode == "L" else 1
    require(end["camera"] == end["mic"] == end["dma"] == 0, "capture error")
    require(end["acquired"] == (0 if mode == "A" else 40 * windows), "incomplete video")
    require(end["blocks"] == (0 if mode == "V" else 100 * windows), "incomplete audio")
    require(all(val >= 0 for val in end.values()), "negative metric")
    require(end["acquired"] == end["returned"] == end["video"] + end["replaced"],
            "unexplained frame loss")
    require(end["blocks"] == end["audio"] + end["dropped"], "unexplained block loss")
    require(end["slots"] == 3, "missing preview buffer")


def read(path, cases, repeats):
    text = path.read_text()
    require(text.startswith("CASE ") and text.endswith("SenseStream PASS\n"), f"{path} incomplete")
    records = text.removeprefix("CASE ").split("\nCASE ")
    expected = [(t, case) for t in ("tcp", "ws") for case in cases] * repeats
    require(len(expected) == len(records), "incomplete or extra cases")
    for (transport, case), record in zip(expected, records):
        title, *lines = record.splitlines()
        require(title == f"{transport} {case}", f"unexpected run {title}")
        if case == "cancel":
            require("cancel closing after 24 records" in lines, "missing cancellation")
            continue
        if case == "idle":
            require("idle takeover and stale close passed" in lines, "missing takeover")
            continue
        end, = [fields(line) for line in lines if " camera=" in line]
        check_sender(case, end)
        for key, field in [("V", "video"), ("A", "audio")]:
            tracks = [fields(line) for line in lines if f" {key} received=" in line]
            if end[field]:
                track, = tracks
                require(track["received"] == end[field], "receiver count differs from sender")
                if field == "audio":
                    require(track["bytes"] == 640 * end["audio"], "wrong PCM byte count")
                    if case == "tail":
                        require(track["tail"] == end["dropped"] == 96, "incorrect final loss")
            else:
                require(not tracks, "unexpected receiver track")
        if case in ("brief", "pause", "long"):
            delay, = [fields(line) for line in lines if " first_returned_video_us=" in line]
            end.update(delay)
        yield transport, case, end


def check_sink(case, lines):
    end, = [fields(line) for line in lines if line.startswith("END ")]
    sink, = [fields(line) for line in lines if line.startswith("SINK ")]
    check_sender(case, end)
    require(sink["video"] == end["video"] and sink["audio"] == end["audio"], "sink counts")
    require(sink["pcm_bytes"] == end["audio"] * 640, "sink size")
    return end


def check_interruption(case, lines):
    """Check a current loopback close, preserving the older limited evidence separately."""
    end, = [fields(line) for line in lines if line.startswith("STREAM cancelled ")]
    sink, = [fields(line) for line in lines if line.startswith("SINK cancelled ")]
    require(all(value >= 0 for row in (end, sink) for value in row.values()), "negative count")
    require(end["camera"] == end["mic"] == end["dma"] == 0, "capture error")
    require(end["v_failed"] == end["a_failed"] == 0, "unexpected incomplete send")
    require(end["acquired"] == end["returned"] ==
            end["video"] + end["replaced"] + end["v_pending"], "unexplained video loss")
    require(end["blocks"] == end["audio"] + end["dropped"] + end["a_pending"],
            "unexplained audio loss")
    require(end["slots"] + end["v_pending"] == 3 and end["v_pending"] <= 1
            and end["a_pending"] <= 4, "queue ownership")
    require(end["video"] == sink["video"] and end["audio"] == sink["audio"]
            and sink["video"] + sink["audio"] == (24 if case == "CANCEL" else 0),
            "sender/receiver disagreement")
    require(end["join_us"] <= sink["close_us"] and end["warmup"] <= 4, "impossible timing or warmup")
    if case == "EARLY":
        require(sink["before_us"] < 50_000 and end["acquired"] == 0, "missed early close")
    elif case == "WARM":
        require(0 < end["warmup"] < 4 and end["acquired"] == 0, "missed warmup close")
    else:
        require(case == "CANCEL" and end["warmup"] == 4, "unexpected cancellation case")
    return sink["close_us"]


def check_cancellations(text):
    """One or more single-case USB commands, optionally interleaving BOTH restarts."""
    durations = []
    for chunk in text.split("LOOP transport=")[1:]:
        title, *lines = chunk.splitlines()
        transport, case = title.split(" case=")
        require(transport in ("tcp", "ws") and lines.count("LOOP END PASS") == 1
                and "LOOP END FAIL" not in lines, "incomplete USB command")
        if case == "BOTH":
            check_sink("both", lines)
        else:
            durations.append(check_interruption(case, lines))
    require(durations, "no interrupted sessions")
    return durations


def check_handoff(text):
    sessions = text.split("SESSION ")[1:]
    require(len(sessions) == 12, "handoff session count")
    cancelled = frames = blocks = 0
    for index, session in enumerate(sessions, 1):
        first, second = ("ws", "tcp") if index % 2 else ("tcp", "ws")
        label, command, *lines = session.splitlines()
        require(label == str(index) and command == f"LOOP transport={first} case=CANCEL",
                "unexpected cancellation order")
        require(lines.count("LOOP END PASS") == 2 and lines[-1] == "LOOP END PASS"
                and "LOOP END FAIL" not in lines, "incomplete handoff")
        boundary = lines.index("LOOP END PASS")
        require(lines[boundary + 1] == f"LOOP transport={second} case=BOTH", "unexpected restart")
        prior, = [fields(line) for line in lines[:boundary] if line.startswith("STREAM cancelled")]
        require(0 < prior["acquired"] == prior["returned"] and prior["blocks"] > 0,
                "cancellation missing data or leaked frame")
        end = check_sink("both", lines[boundary + 2:])
        cancelled += prior["returned"]
        frames += end["video"]
        blocks += end["audio"]
    print(f"handoff pairs={len(sessions)} cancelled_returns={cancelled} video={frames} audio={blocks}")


def check_loopback(path, transport):
    text = path.read_text()
    require(text.endswith("LOOP END PASS\n"), "loopback incomplete")
    chunks = text.split(f"LOOP transport={transport} case=")[1:]
    cases = [name for name in CASES if name != "idle"]
    require(len(chunks) == len(cases), "loopback case count")
    frames, blocks = 0, 0
    for case, chunk in zip(cases, chunks):
        name, *lines = chunk.splitlines()
        require(name.lower() == case, "loopback order")
        if case == "cancel":
            result, = [fields(line) for line in lines if line.startswith("STREAM cancelled")]
            require(result["acquired"] == result["returned"], "cancellation leaked frame")
            continue
        end = check_sink(case, lines)
        frames += end["acquired"]
        blocks += end["blocks"]
    print(f"loopback {transport} completed={len(cases) - 1} frames={frames} blocks={blocks}")


def check_slow(text, repeats):
    # One completed send should not occupy the whole capture window. This
    # rejects the 1.75 s near misses as well as the incomplete sessions.
    cases = text.split("LOOP transport=ws case=SLOW\n")[1:]
    require(len(cases) == repeats and repeats > 0, "unexpected slow-reader run count")
    durations = []
    received = 0
    for case in cases:
        lines = case.splitlines()
        require(lines[-1] == "LOOP END PASS" and not any("failed" in s for s in lines),
                "failed or incomplete slow-reader trial")
        end, = [fields(line) for line in lines if line.startswith("END ")]
        sink, = [fields(line) for line in lines if line.startswith("SINK ")]
        check_sender("slow", end)
        require(sink["video"] == end["video"] and sink["audio"] == 0, "viewer count")
        require(4 < sink["video"] < 40, "expected both recovery and pressure")
        require(0 < end["send_us"] < end["camera_us"], "send exceeded capture window")
        durations.append(end["send_us"])
        received += sink["video"]
    print(f"WS SLOW runs={len(cases)} delivered={received}/{40 * len(cases)} "
          f"send_us={min(durations)}..{max(durations)}")


def report():
    completed = []
    for run, (cases, repeats) in RUNS.items():
        path = Path(__file__).parent / "results" / f"media-{run}.txt"
        groups = defaultdict(list)
        for transport, case, result in read(path, cases, repeats):
            groups[transport, case].append(result)
            completed.append(result)
        for (transport, case), rows in groups.items():
            def total(k):
                return sum(row[k] for row in rows)

            delays = [row["first_returned_video_us"] for row in rows if "first_returned_video_us" in row]
            print(f"{run:6} {transport:3} {case:6} runs={len(rows)} "
                  f"frames={total('video')}/{total('acquired')} blocks={total('audio')}/{total('blocks')} "
                  f"max_send_us={max(r['send_us'] for r in rows)} "
                  f"max_hold_us={max(r['hold_us'] for r in rows)}",
                  f"median_resume_us={median(delays)}" if delays else "")

    print(f"completed={len(completed)}",
          *(f"{key}={sum(row[key] for row in completed)}"
            for key in ("acquired", "returned", "video", "replaced", "blocks", "audio", "dropped", "dma")))
    values = {"min": "internal_min", "largest": "smallest_largest_block", "stack": "sender_stack_min",
              "camera_stack": "camera_stack_min", "mic_stack": "mic_stack_min"}
    print(*(f"{label}={min(row[key] for row in completed if row[key])}" for key, label in values.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cancel", type=Path, help="verify new EARLY, WARM, CANCEL and BOTH USB trials")
    mode.add_argument("--slow", type=Path, help="verify ten new consecutive WS SLOW traces")
    args = parser.parse_args()
    if args.cancel:
        durations = check_cancellations(args.cancel.read_text())
        print(f"Cancelled sessions={len(durations)} close_us={min(durations)}..{max(durations)}")
    elif args.slow:
        check_slow(args.slow.read_text(), 10)
    else:
        root = Path(__file__).parent / "results"
        report()
        check_loopback(root / "loop-tcp.txt", "tcp")
        check_loopback(root / "loop-ws.txt", "ws")
        check_slow((root / "loop-slow.txt").read_text(), 10)
        check_handoff((root / "loop-handoff.txt").read_text())
