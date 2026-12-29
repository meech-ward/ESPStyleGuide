"""Check complete 48-poll panel cycles and compare the observed HTTP timings."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "RoomMonitor"))
from Trial.report import PANEL, require, stats

FETCH = re.compile(
    r"FETCH n=([1-9]\d*) mode=(fresh|reuse) timeout_ms=1200 carried=([01]) connects=([01]) "
    r"open_us=([1-9]\d*) headers_us=(\d+) body_us=(\d+) total_us=([1-9]\d*) "
    r"status=(0|[1-5]\d\d) result=(ok|offline|invalid) kept=([01])")
CYCLE = 48


class Fetch(NamedTuple):
    n: int
    mode: str
    carried: int
    connects: int
    open_us: int
    headers_us: int
    body_us: int
    total_us: int
    status: int
    result: str
    kept: int


def _fetch(row, number, carried):
    f = Fetch(int(row[1]), row[2], *map(int, row.groups()[2:9]), row[10], int(row[11]))
    mode = ("fresh", "reuse", "reuse", "fresh")[(number - 1) % CYCLE // 12]
    require(f.n == number and f.mode == mode, f"expected {mode} poll {number}")
    require(f.carried == carried, f"wrong carried flag at {number}")
    require(not f.kept or (mode == "reuse" and number % 12 and f.result == "ok"),
            f"cannot keep this connection at {number}")
    require(f.open_us + f.headers_us + f.body_us == f.total_us < 2**63, f"wrong total at {number}")
    # IDF's synchronous open can connect once, then fail while sending.
    # With a retained handle it skips connect. The callback counts actual opens.
    require(not (carried and f.connects), f"new connection on a carried poll at {number}")
    require(carried or f.connects or not (f.headers_us or f.status), f"missing connection at {number}")
    require((f.status == 200) == (f.result != "offline") and
            (not f.status or f.headers_us) and (f.result != "offline" or not f.body_us),
            f"inconsistent HTTP result at {number}")
    return f


class View(NamedTuple):
    poll: int
    state: str
    seq: int
    age: int
    boot: str
    values: tuple


def _view(row, last, polls, line):
    state, boot = row[1], row[5]
    seq, age, poll = map(int, (row[2], row[3], row[4]))
    values = tuple(map(int, row.groups()[5:]))
    require(last.poll <= poll <= len(polls), f"unexpected display poll at line {line}")
    if seq:
        require(poll and int(boot, 16) and seq < 2**32 and age <= 86400 and
                state not in ("SET SOURCE", "WAITING") and (state != "LIVE" or age < 12) and
                (state != "STALE" or age >= 12), f"invalid reading at line {line}")
        ppm, temp, rh = values
        require(ppm <= 65535 and -45000 <= temp <= 130000 and rh <= 100000,
                f"reading out of range at line {line}")
    else:
        require(not (int(boot, 16) or age or any(values)) and state not in ("LIVE", "STALE"),
                f"invalid empty view at line {line}")

    # /latest retains the last reading on a sensor fault within the same boot.
    require(not last.seq or (last.boot == boot and seq >= last.seq),
            f"changed boot or regressed sequence at line {line}")
    if seq == last.seq:
        require(values == last.values and age >= last.age, f"changed sample or age at line {line}")
    if not poll:
        require(state in ("SET SOURCE", "WAITING") and (last.state != "WAITING" or state == "WAITING"),
                f"invalid startup at line {line}")
    elif poll == last.poll:
        expected = "STALE" if last.state == "LIVE" and age >= 12 else last.state
        require(seq == last.seq and state == expected, f"contradictory redraw at line {line}")
    else:
        result = polls[-1].result
        if result == "ok":
            require(state in ("LIVE", "STALE", "SENSOR", "WAITING"), f"wrong view for poll {poll}")
        else:
            expected = "OFFLINE" if result == "offline" else "BAD DATA"
            require(state == expected and seq == last.seq, f"wrong retained view for poll {poll}")
    return View(poll, state, seq, age, boot, values)


def _parse(lines, cycles):
    polls, states = [], []
    last = View(0, "SET SOURCE", 0, 0, "0" * 16, (0, 0, 0))
    redraws = 0
    for line, text in enumerate(lines, 1):
        if row := FETCH.fullmatch(text):
            require(last.poll == len(polls), f"missing view for poll {len(polls)}")
            polls.append(_fetch(row, len(polls) + 1, polls[-1].kept if polls else 0))
        else:
            row = PANEL.fullmatch(text)
            require(row, f"expected FETCH or SPI DISPLAY state at line {line}")
            # A timer redraw can print the old view after FETCH but before
            # the panel task consumes the new snapshot.
            view = _view(row, last, polls, line)
            if view.poll != last.poll:
                states.append(view.state)
            elif view.poll:
                redraws += 1
            last = view
    require(len(polls) == cycles * CYCLE, f"expected {cycles * CYCLE} polls, saw {len(polls)}")
    require(last.poll == len(polls), f"missing view for poll {len(polls)}")
    require(last.seq, "need at least one reading with a boot ID")
    return polls, states, redraws, last.boot


def _stage(f):
    if f.status:
        return "http_status"
    if f.headers_us:
        return "headers"
    # No connection event on a cold attempt proves open failed. Otherwise
    # a zero-length header measurement is indistinguishable from a skipped call.
    return "open_or_headers" if f.carried or f.connects else "open"


def _mode(polls, mode):
    rows = [f for f in polls if f.mode == mode]
    ok = [f for f in rows if f.result == "ok"]
    offline = [f for f in rows if f.result == "offline"]
    carried = sum(f.carried for f in rows)
    reused = sum(f.carried for f in ok)
    return dict(polls=len(rows), connects=sum(f.connects for f in rows), carried=carried,
                reuse_success=reused, failed_carried=carried - reused,
                offline=len(offline), offline_stage=dict(Counter(_stage(f) for f in offline)),
                offline_us=stats([f.total_us for f in offline]),
                invalid=len(rows) - len(ok) - len(offline),
                success_us=stats([f.total_us for f in ok]),
                open_us=stats([f.open_us for f in ok]),
                headers_us=stats([f.headers_us for f in ok]),
                body_us=stats([f.body_us for f in ok]))


def _paired(polls):
    # Pair equal numbers of scheduled polls within each cycle. A cycle with
    # no success on one side still contributes its failure count.
    differences = {key: [] for key in ("offline", "median_success_us", "p95_success_us")}
    for start in range(0, len(polls), CYCLE):
        block = polls[start:start + CYCLE]
        a, b = _mode(block, "fresh"), _mode(block, "reuse")
        differences["offline"].append(b["offline"] - a["offline"])
        if a["success_us"] and b["success_us"]:
            for key in ("median", "p95"):
                differences[key + "_success_us"].append(b["success_us"][key] - a["success_us"][key])
    return {key: stats(values) for key, values in differences.items()}


def _runs(polls):
    # Preserve adjacency across mode changes. No timestamps cover the waits
    # between requests, so these sums describe only time in the failed calls.
    for failed, group in groupby(polls, key=lambda f: f.result != "ok"):
        if failed:
            run = list(group)
            yield dict(first=run[0].n, last=run[-1].n, polls=len(run),
                       by_mode=dict(Counter(f.mode for f in run)),
                       request_us=sum(f.total_us for f in run))


def report(path, cycles):
    require(type(cycles) is int and cycles > 0, "cycles must be a positive integer")
    raw = Path(path).read_bytes()
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    polls, states, redraws, boot = _parse(lines, cycles)
    result = dict(capture_sha256=sha256(raw).hexdigest(), boot=boot, cycles=cycles,
                  polls=len(polls), timeout_ms=1200, redraws=redraws,
                  paired_reuse_minus_fresh=_paired(polls), failed_runs=list(_runs(polls)))
    for mode in ("fresh", "reuse"):
        result[mode] = _mode(polls, mode)
        result[mode]["first_views"] = dict(Counter(states[f.n - 1] for f in polls if f.mode == mode))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--cycles", type=int, required=True)
    parser.add_argument("--check", type=Path, help="compare the full report, including the raw capture digest")
    args = parser.parse_args()
    try:
        result = report(args.capture, args.cycles)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "report or capture digest differs from expected")
        print(json.dumps(result, indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot verify panel run. {error}")
