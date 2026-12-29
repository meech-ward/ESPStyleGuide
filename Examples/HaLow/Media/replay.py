"""Match USB logs from the two endpoints. Times are local to each endpoint."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Link"))
from replay_pair import Pair, require


def report(pair, role, fields, prefix="MEDIA"):
    pattern = " ".join(f"{key}=(0|[1-9][0-9]*)" for key in fields.split())
    line, match = pair.take(role, prefix + " " + pattern)
    return line, dict(zip(fields.split(), map(int, match.groups())))


def sensors(pair, frames, interrupted=False):
    _, c = report(pair, "station",
                  "capture camera pending_in replaced stale taken released pending mic samples "
                  "nonzero varying dma period_us camera_stack mic_stack")
    # A disconnect can interrupt one borrowed frame before its final write.
    if frames is not None:
        require(frames <= c["taken"] <= frames + int(interrupted), "Unexpected number of borrows")
    require(c["pending_in"] <= 1 and c["pending"] <= 1 and c["taken"] == c["released"] and
            c["capture"] + c["pending_in"] == c["replaced"] + c["stale"] + c["taken"] + c["pending"],
            "Camera accounting mismatch")
    require(not (c["mic"] or c["camera"] or c["dma"]), "Capture driver failure")
    require(0 < c["camera_stack"] <= 4096 and 0 < c["mic_stack"] <= 4096, "Invalid worker watermark")
    require(0 < c["nonzero"] <= c["samples"] and c["samples"] % 320 == 0 and
            0 < c["varying"] <= c["samples"] // 320 and
            abs(c["samples"] - .016 * c["period_us"]) <= 2240, "Missing or implausible mic activity")
    return c


WRITES = {"S": "Split writes", "N": "TCP_NODELAY", "J": "Joined records", "F": "Batched writes"}


def timeline(pair, end, late, writes):
    trace = {"label": WRITES[writes], "crc": end["crc"], "fps": end["fps"]}
    for track in ("audio", "video"):
        _, row = pair.take("ap", rf"MEDIA {track}_us=([0-9,]+)")
        times = list(map(int, row[1].split(",")))
        require(len(times) == end[track] and times == sorted(times) and times[-1] <= end["elapsed_us"],
                "Bad receiver timestamps")
        trace[track + "_us"] = times
    audio = trace["audio_us"]
    require(audio[0] == 0, "Invalid time origin")
    for i, stamp in enumerate(trace["video_us"]):
        at = i * (50 // end["fps"])
        require(audio[at] <= stamp <= audio[at + 1], "Wrong arrival order")
    for ms in (50, 100, 200, 400):
        missed = sum(t > 20000 * i + ms * 1000 for i, t in enumerate(audio))
        require(late[f"late{ms}"] == missed, "Late count disagrees with arrivals")
    return trace


def start_pair(log, images):
    pair = Pair(log, images)
    pair.start()
    pair.take("ap", r"LINK up=1 ms=[1-9]\d*")
    ip, _ = pair.take("ap", r"WIFI ip=192\.0\.2\.1")
    join, _ = pair.take("station", "TEST join")
    require(join == ip + 1, "Out of order station join")
    _, up = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
    last, _ = pair.take("station", r"WIFI ip=192\.0\.2\.2")
    require(last > join, "Missing association")
    return pair, last, up


def datagrams(log, images, order):
    """Count usable datagrams. Only a matching AP summary earns a trial."""
    rounds = len(order)
    require(1 <= rounds <= 25 and set(order) <= set("UV"), "Invalid datagram order")
    pair, last, _ = start_pair(log, images)
    trials, runs = [], set()
    for mode in order:
        listen, _ = pair.take("test", f"listen mode={mode}")
        ready, _ = pair.take("ap", f"MEDIA listen={mode}")
        send, _ = pair.take("test", "send fps=5")
        require((listen, ready, send) == (last + 1, last + 2, last + 3), "UDP start order")
        if images.get("pacing") == "consecutive-only":
            require(mode == "U", "Original image does not support spread pacing")
        else:
            policy, _ = pair.take("station", f"MEDIA pacing={mode}")
            require(policy == send + 1, "Missing station pacing")
        staged, sent = report(pair, "station", "run audio video fragments", "UDP SENT")
        require(send < staged and sent["run"] not in runs and sent["run"] <= 0xffffffff, "UDP identity")
        if images.get("udp_run") == "per-boot":
            require(sent["run"] == len(trials) + 1, "Wrong UDP trial number")
        runs.add(sent["run"])
        require(0 < sent["audio"] <= 500 and sent["video"] <= 50 and
                sent["video"] <= sent["fragments"] <= 500, "Bad local datagram counts")
        trial = {"mode": mode, "sent": sent}
        for role in ("station", "ap"):
            line, end = report(pair, role,
                               "run audio video bytes audio_lost video_lost audio_late video_late "
                               "audio_gap_us video_gap_us bad elapsed_us error", "UDP END role=" + role)
            require(line > send and end["run"] == sent["run"] and end["error"] == 0 and
                    0 < end["elapsed_us"] <= 14_500_000, "Invalid UDP summary")
            audio, video = end["audio"], end["video"]
            require(0 < audio <= sent["audio"] and video <= sent["video"] and
                    audio + end["audio_lost"] == 500 and video + end["video_lost"] == 50 and
                    end["audio_late"] <= audio and end["video_late"] <= video, "Bad delivery accounting")
            require(audio * 640 + video * 4 <= end["bytes"] <= audio * 640 + video * 11520,
                    "Invalid UDP byte count")
            if role == "ap":
                for track in ("audio", "video"):
                    gap = end[track + "_gap_us"]
                    require(gap <= end["elapsed_us"] and (end[track] >= 2 or gap == 0),
                            "Impossible receiver gap")
            if role == "station":
                require(end["elapsed_us"] >= 9_980_000, "Early completion")
                trial["capture"] = sensors(pair, None)
                require(sent["video"] <= trial["capture"]["taken"] <= 50, "Invalid camera count")
            else:
                for key in end:
                    if key != "elapsed_us":
                        require(end[key] == trial["station"][key], f"UDP mismatch in {key}")
            status, memory = report(pair, role, "status stack free low psram")
            require(memory["status"] == 0 and 0 < memory["stack"] <= 8192 and
                    0 < memory["low"] <= memory["free"] and memory["psram"] > 0, "Memory or status")
            last = max(last, status)
            trial[role] = end | memory
        trials.append(trial)
    pair.finish(last, 50 + rounds * 25)
    return trials


def check(log, images, rates, dump=False, restart=False, writes="S"):
    require(writes in WRITES, "Unknown write mode")
    require(1 <= len(rates) <= 25 and all(rate in (1, 2, 5, 10, 25) for rate in rates), "Bad schedule")
    require((not dump or len(rates) == 1) and (not restart or len(rates) >= 3), "Bad mode")
    pair, last, up = start_pair(log, images)
    runs = set()
    trials = []
    mode = "R" if dump else "L"
    for index, rate in enumerate(rates):
        interrupted = restart and index == 1
        listen, _ = pair.take("test", f"listen mode={mode}")
        ready, _ = pair.take("ap", f"MEDIA listen={mode}")
        send, _ = pair.take("test", f"send fps={rate}")
        require(listen == last + 1 and ready == listen + 1 and send == ready + 1, "Start order")
        trial = {}
        policy, _ = pair.take("station", f"MEDIA writes={writes}")
        require(policy == send + 1, "Missing write policy")
        last = send
        for role in ("station",) if interrupted else ("station", "ap"):
            line, end = report(pair, role,
                               "run fps audio video bytes crc elapsed_us audio_gap_us video_gap_us buffer_us error",
                               "MEDIA END role=" + role)
            require(line > send and end["run"] <= 0xffffffff and end["crc"] <= 0xffffffff, "Invalid run")
            require(end["fps"] == rate and 0 < end["elapsed_us"] <= 30_000_000, "Timing or fps")
            require(0 < end["audio_gap_us"] <= end["elapsed_us"] and
                    0 < end["video_gap_us"] <= end["elapsed_us"] and
                    end["buffer_us"] <= end["elapsed_us"], "Invalid gap")
            audio, video = end["audio"], end["video"]
            require(640 * audio + 4 * video <= end["bytes"] <= 640 * audio + 16384 * video, "Payload length")
            if interrupted:
                require(end["error"] and 0 < audio < 500 and 0 < video < 10 * rate, "Expected partial write")
            else:
                require((end["error"], audio, video) == (0, 500, 10 * rate), "Incomplete delivery")
            if role == "station":
                require(end["run"] not in runs, "Repeated run")
                runs.add(end["run"])
                require(interrupted or end["elapsed_us"] >= 9_980_000, "Impossible sender pacing")
                trial["capture"] = sensors(pair, video, interrupted)
            else:
                for field in ("run", "crc", "bytes"):
                    require(end[field] == trial["station"][field], "Endpoints disagree on " + field)
                _, late = report(pair, role, "late50 late100 late200 late400")
                require(500 > late["late50"] >= late["late100"] >= late["late200"] >= late["late400"],
                        "Non-monotonic late counts")
                trial["late"] = late
                if dump:
                    trial["timing"] = timeline(pair, end, late, writes)
                    pair.take("ap", f'MEDIA export={end["bytes"] + 3 * (audio + video)}')
            status, memory = report(pair, role, "status stack free low psram")
            require(memory["status"] == end["error"] and 0 < memory["stack"] <= 8192 and
                    0 < memory["low"] <= memory["free"] and memory["psram"] > 0, "Memory or status")
            last = max(last, status)
            trial[role] = end | memory
        if interrupted:
            reset, _ = pair.boot("ap")
            lost, down = pair.take("station", r"LINK up=0 ms=([1-9]\d*)")
            rejoin, _ = pair.take("ap", "TEST rejoin")
            pair.take("ap", r"LINK up=1 ms=[1-9]\d*")
            ip, _ = pair.take("ap", r"WIFI ip=192\.0\.2\.1")
            back, recovered = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
            require(reset == policy + 1 and pair.times[reset] - pair.times[send] >= 3_000_000 and
                    reset < line < last < lost < rejoin < ip < back and
                    pair.times[rejoin] - pair.times[reset] >= 8_000_000 and
                    int(up[1]) < int(down[1]) < int(recovered[1]), "Interruption or recovery order")
            last, _ = pair.take("station", r"WIFI ip=192\.0\.2\.2")
            trial["recovery_us"] = pair.times[back] - pair.times[reset]
        trials.append(trial)
    pair.finish(last, 100 + len(rates) * 35)
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("fps", nargs="*", type=int)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--udp", metavar="ORDER", default="")
    parser.add_argument("--writes", choices=WRITES, default="S")
    parser.add_argument("--dump", action="store_true")
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--trace", type=Path, help="export the arrival clock for playout.py")
    args = parser.parse_args()
    if args.trace and not args.dump:
        parser.error("--trace requires --dump")
    log, images = args.log.read_text(), json.loads(args.images.read_text())
    if args.udp:
        if args.fps or args.dump or args.restart or args.writes != "S":
            parser.error("UDP uses 5 fps with no TCP options")
        trials = datagrams(log, images, args.udp)
    else:
        trials = check(log, images, args.fps, args.dump, args.restart, args.writes)
    if args.trace:
        with args.trace.open("x") as output:
            print(json.dumps(trials[0]["timing"]), file=output)
    print(json.dumps(trials, indent=2))
