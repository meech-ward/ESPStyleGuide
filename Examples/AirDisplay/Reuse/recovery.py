"""Verify one 24-poll dual-console interruption experiment offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from .report import FETCH, PANEL, View, _fetch, _view, require
else:
    from report import FETCH, PANEL, View, _fetch, _view, require
from Archive.reconcile import SAMPLE


def interruption(start, events, polls, fetched, views, displayed):
    mode = polls[start].mode
    command, first, second, lease = events
    n, at = command[2], command[1]  # 1-based anchor. polls[n] is the next request.
    require(command[0] == "drop" and start+2 <= n <= start+5 and
            {first[0], second[0]} == {"down", "ack"} and first[2] == second[2] == n
            and lease[0] == "lease", f"{mode} missing ordered station loss and return")
    require(780 <= at - fetched[n-1] < 1000, f"{mode} missed drop window")
    baseline, failed = polls[n-1], polls[n]
    anchor = views[n-1]
    require(anchor.state == "LIVE" and baseline.result == "ok" and
            (not start or (baseline.carried and baseline.kept)), f"{mode} missing baseline")
    require(failed.carried == bool(start) and failed.result == "offline" and not failed.status,
            f"{mode} inconclusive, no transport failure on the targeted request")

    # The lease can precede a timed-out call's return. The next success
    # must open a new connection and show a live view in this same block.
    i = n
    while i < start + 12 and polls[i].result == "offline":
        require(not polls[i].status and views[i].state == "OFFLINE" and views[i].seq == anchor.seq,
                f"{mode} missing retained offline evidence at {i+1}")
        i += 1
    require(i < start+12 and lease[2] <= i and polls[i].connects and not polls[i].carried
            and views[i].state == "LIVE", f"{mode} missing cold recovery after lease")
    newer = next((v for v in views[i:start+12] if v.state == "LIVE" and v.seq > anchor.seq), None)
    require(newer, f"{mode} no later conversion after recovery")
    carried = next((f.n for f in polls[i+1:start+12] if f.carried and views[f.n-1].state == "LIVE"), None)
    require(not start or carried, "reuse never resumed after cold recovery")
    return dict(drop_after=n, retained_seq=anchor.seq, first_failure=n+1, offline_polls=i-n,
                cold_live=i+1, cold_seq=views[i].seq, newer_live=newer.poll, newer_seq=newer.seq,
                resumed_reuse=carried, host_ms_to_lease=lease[1]-at, host_ms_to_live=displayed[i]-at)


def report(path):
    raw = Path(path).read_bytes()
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    header = re.fullmatch(r"START boot=([0-9a-f]{16})", lines[0])
    require(header and int(header[1], 16), "missing sensor boot")
    boot = header[1]
    samples, events = {}, []
    polls, views, fetched, displayed = [], [], [], []
    last = View(0, "SET SOURCE", 0, 0, "0"*16, (0, 0, 0))
    clock, acquired = 0, -1
    for line, text in enumerate(lines[1:], 2):
        timed = re.fullmatch(r"(\d+) (.+)", text)
        require(timed and clock <= int(timed[1]) <= 180000, f"bad USB time at line {line}")
        clock, body = int(timed[1]), timed[2]
        if row := SAMPLE.fullmatch(body):
            seq, ms, ppm, temp, rh = map(int, row.groups()[:5])
            require(0 < seq < 2**32 and ms > acquired and
                    (not samples or seq == next(reversed(samples))+1) and
                    ppm <= 65535 and -45000 <= temp <= 130000 and rh <= 100000,
                    f"bad or missing monitor sample at line {line}")
            samples[seq] = (ppm, temp, rh)
            acquired = ms
        elif row := FETCH.fullmatch(body):
            require(samples and len(polls) == last.poll < 24, f"missing view at line {line}")
            polls.append(_fetch(row, last.poll+1, polls[-1].kept if polls else 0))
            fetched.append(clock)
        elif row := PANEL.fullmatch(body):
            view = _view(row, last, polls, line)
            if view.poll != last.poll:
                views.append(view)
                displayed.append(clock)
            last = view
        elif body == "END polls=24":
            require(line == len(lines), "rows after end")
        else:
            if body == f"DROP after={len(polls)}":
                require(last.poll == len(polls) and last.state == "LIVE", "DROP without live baseline")
                event = "drop"
            elif body == "WIFI drop=ESP_OK":
                event = "ack"
            elif re.fullmatch(r"WIFI disconnected reason=8 rssi=-?\d+", body):
                event = "down"
            elif body == "WIFI lease":
                event = "lease"
            else:
                raise ValueError(f"unexpected row at line {line}")
            events.append((event, clock, len(polls)))

    require(len(polls) == len(views) == 24 and lines[-1].endswith(" END polls=24"), "partial capture")
    require(len(events) == 8, "expected two complete station losses")
    for view in views:
        if view.seq:
            require(view.boot == boot and samples.get(view.seq) == view.values,
                    f"monitor and panel disagree at poll {view.poll}")
    result = dict(capture_sha256=sha256(raw).hexdigest(), boot=boot, polls=len(polls),
                  first_seq=min(samples), last_seq=max(samples),
                  other_errors=[f.n for f in polls if f.result != "ok"])
    for offset in (0, 12):
        window = events[:4] if not offset else events[4:]
        item = interruption(offset, window, polls, fetched, views, displayed)
        result[polls[offset].mode] = item
        for n in range(item["first_failure"], item["cold_live"]):
            result["other_errors"].remove(n)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--check", type=Path, help="compare full report and capture digest")
    args = parser.parse_args()
    try:
        result = report(args.capture)
        if args.check:
            require(json.dumps(result, sort_keys=True) == json.dumps(json.loads(args.check.read_text()), sort_keys=True),
                    "report or capture digest differs")
        print(json.dumps(result, indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot verify recovery. {error}")
