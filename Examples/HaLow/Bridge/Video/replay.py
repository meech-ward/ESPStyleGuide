"""Check every frame decision and recompute command latency from the two endpoints."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))
from Audio.replay import PERIOD as sample_period, check as check_audio, playout

PERIOD = 50_000
PHASE = PERIOD // 2
BUDGET = 100_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def latency(ages):
    if not ages:
        return None
    ordered = sorted(ages)
    return dict(p95=ordered[(95 * len(ordered) - 1) // 100], maximum=ordered[-1],
                over_100ms=sum(age > BUDGET for age in ages))


def mixed(trace):
    audio, offset = trace["audio"], trace["offset_us"]
    check_audio(audio)
    end = offset + trace["seconds"] * 1_000_000
    require(type(offset) is int and 0 <= offset and end <= audio["count"] * sample_period
            and audio["path"] == ("loopback" if trace["network"] == "loopback" else "tagged")
            and not audio["pause_ms"], "Audio doesn't cover the trial")
    arrivals = {}
    for seq, stamp in audio["rx"]["events"]:
        arrivals.setdefault(seq, stamp)
    first = (offset + sample_period - 1) // sample_period
    stop = (end + sample_period - 1) // sample_period
    # Rebase both the play clock and arrivals to the first overlapping audio block.
    window = [arrivals[i] - first * sample_period if i in arrivals else None for i in range(first, stop)]
    return dict(missing=window.count(None), blocks=len(window),
                playout_ms={str(ms): playout(window, ms) for ms in (20, 40, 80, 160)})


def summarize(trace):
    require(type(trace["format"]) is int and trace["format"] == 1 and trace["path"] in ("shared", "split")
            and trace["network"] in ("ethernet", "loopback"), "Bad header")
    seconds, kib, credits = (trace[k] for k in ("seconds", "kib", "credits"))
    require(all(type(x) is int for x in (seconds, kib, credits)) and 1 <= seconds <= 30
            and kib in (0, 12, 24, 40) and credits in (1, 8), "Bad load")
    count = 20 * seconds
    frames, commands = trace["frames"], trace["commands"]
    require(len(frames) == (count if kib else 0) and len(commands) == count, "Missing ticks")
    deliveries = [[], []]
    pending = []
    latest = -1
    last = {}
    for seq in range(count):
        for kind, rows in enumerate((frames, commands)):
            if not rows:
                continue
            row = rows[seq]
            due = seq * PERIOD + kind * PHASE
            require(len(row) in (2, 4) and all(type(x) is int for x in row)
                    and row[0] == seq and max(latest, due) <= row[1] < seconds * 1_000_000 + 6_000_000,
                    "Bad source tick")
            latest = row[1]
            if not kind:
                pending = [ack for ack in pending if ack > latest]
                # An ACK in the same clock tick may be observed on either side of the decision.
                at_limit = len(pending) >= credits
                stale = latest >= due + PERIOD
                if len(row) == 2:
                    require(stale or at_limit or (len(deliveries[0]) >= credits
                            and deliveries[0][-credits][3] == latest), "Unexplained skip")
                    continue
                require(not stale and not at_limit, "Exceeded frame budget")
            require(len(row) == 4, "Skipped command")
            _, sent, peer, ack = row
            stream = kind if trace["path"] == "split" else 0
            old_peer, old_ack = last.get(stream, (-1, -1))
            require(sent <= peer <= ack <= seconds * 1_000_000 + 6_000_000
                    and peer >= old_peer and ack >= old_ack, "Invalid stream order")
            last[stream] = peer, ack
            if not kind:
                pending.append(ack)
            deliveries[kind].append(row)
    images, probes = deliveries
    stats = dict(accepted=len(images), skipped=len(frames) - len(images),
                commands=len(probes), frame_us=latency([p - i * PERIOD for i, _, p, _ in images]),
                command_us=latency([p - i * PERIOD - PHASE for i, _, p, _ in probes]),
                ack_us=latency([a - i * PERIOD - PHASE for i, _, _, a in probes]),
                max_dispatch_us=max(s - i * PERIOD - PHASE for i, s, _, _ in probes))
    if "audio" in trace or "offset_us" in trace:
        stats["audio"] = mixed(trace)
    return stats


def check(trace):
    result = summarize(trace)
    require(json.dumps(result, sort_keys=True) == json.dumps(trace["stats"], sort_keys=True), "Summary mismatch")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, nargs="+")
    for path in parser.parse_args().capture:
        print(path.name, json.dumps(check(json.loads(path.read_text()))))
