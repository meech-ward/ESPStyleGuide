"""Account for every panel poll, including an unfinished timeout block."""
import argparse
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
import json
from pathlib import Path

from trial import FILES, PANEL, POLL, packet, verify
from report import REJECTED, STORE, require


@dataclass
class Poll:
    n: int
    timeout_ms: int
    elapsed_ms: int
    result: str
    state: str
    seq: int
    age_s: int
    values: dict
    redraws: int = 0


def pair(lines):
    """After trial.verify checks the payloads, bind each request to its first view."""
    polls = []
    pending = None
    for line in lines:
        if row := POLL.fullmatch(line):
            require(not pending, "missing display before next poll")
            pending = row
            continue
        view = PANEL.fullmatch(line)
        require(view, "unrecognized panel row")
        state, seq, age, n = view[1], int(view[2]), int(view[3]), int(view[4])
        if n == 0:
            require(not polls and not seq and state in ("SET SOURCE", "WAITING"), "unexpected source change")
        elif n == len(polls):
            # A timer redraw can print before the panel consumes a pending result.
            old = polls[-1]
            expected = "STALE" if old.state == "LIVE" and age >= 12 else old.state
            require(seq == old.seq and state == expected and age >= old.age_s, f"bad redraw at {n}")
            old.age_s = age
            old.redraws += 1
        else:
            require(pending and n == len(polls)+1 == int(pending[1]), "missing or reordered poll")
            result = pending[4]
            if result == "ok":
                require(state in ("LIVE", "STALE", "SENSOR", "WAITING"), f"wrong success view at {n}")
            else:
                retained = polls[-1].seq if polls else 0
                require(state == result and seq == retained, f"wrong retained view at {n}")
            values = dict(ppm=int(view[6]), temp_mc=int(view[7]), rh_milli=int(view[8])) if seq else {}
            polls.append(Poll(n, int(pending[2]), int(pending[3]), result, state, seq, age, values))
            pending = None
    require(not pending and polls, "missing final view")
    return polls


def failures(polls, live):
    # Keep consecutive failures together even across timeout block boundaries.
    for failed, rows in groupby(polls, key=lambda p: p.result != "ok"):
        if not failed:
            continue
        run = list(rows)
        index = bisect_left(live, run[0].n)
        before = live[index-1] if index else None
        after = live[index] if index < len(live) else None
        yield dict(first=run[0].n, last=run[-1].n, polls=len(run),
                   results=dict(Counter(p.result for p in run)),
                   timeout_ms=dict(Counter(str(p.timeout_ms) for p in run)),
                   request_ms=sum(p.elapsed_ms for p in run), prior_live=before,
                   retained_seq=run[0].seq, retained_values=run[0].values, last_age_s=run[-1].age_s,
                   next_live=after, next_seq=polls[after-1].seq if after else None)


def history(folder, images):
    # The original replay checks each view against this boot's raw sensor
    # fields and reconciles flash admission with the receiver. Keep its
    # balanced comparison unchanged, then include the rest of the polls.
    trial = verify(folder, images)
    display = trial["display"]
    decisions = {"rejected": set(), "saved": set()}
    for line in (folder / "01.txt").read_text().splitlines():
        if row := REJECTED.fullmatch(line):
            decisions["rejected"].add(int(row[2]))
        elif (row := STORE.fullmatch(line)) and row[1] == "saved":
            decisions["saved"].add(int(row[3]))

    polls = pair((folder / "panel.txt").read_text().splitlines())
    timing = display["timing"]
    require(len(polls) == timing["compared"] + timing["extra_polls"], "timing coverage differs")
    live = [p.n for p in polls if p.state == "LIVE"]
    require(live, "no live panel observation")
    seen = {polls[n-1].seq for n in live}
    require(len(seen) == display["views"]["distinct_live"] and
            sorted(seen & decisions["rejected"]) == display["live_despite_rejection"],
            "live reading coverage differs")

    def coverage(ids):
        hits = [n for n in live if polls[n-1].seq in ids]
        return dict(readings=len(ids), live_readings=len(seen & ids), unseen=sorted(ids - seen),
                    live_polls=len(hits), first_live=hits[0], last_live=hits[-1],
                    first_seq=polls[hits[0]-1].seq, last_seq=polls[hits[-1]-1].seq)

    span = polls[live[0]-1:live[-1]]
    by_timeout = {}
    for timeout in (1200, 2000):
        group = [p for p in span if p.timeout_ms == timeout]
        slow = [dict(poll=p.n, elapsed_ms=p.elapsed_ms) for p in group if p.state == "LIVE" and p.elapsed_ms > 1200]
        by_timeout[str(timeout)] = dict(polls=len(group), failures=sum(p.result != "ok" for p in group),
                                        live_over_1200_ms=slow)
    return dict(boot=trial["delivery"]["boots"][0]["boot"], panel_sha256=display["sha256"],
                polls=len(polls), redraws=sum(p.redraws for p in polls),
                live_window=dict(first=live[0], last=live[-1], polls=len(span), live_polls=len(live),
                                 by_timeout=by_timeout),
                rejected=coverage(decisions["rejected"]), saved=coverage(decisions["saved"]),
                failures=list(failures(polls, live)), after_last_live=len(polls)-live[-1],
                balanced_polls=timing["compared"],
                partial_block=[p.n for p in polls[timing["compared"]:]])


def replay(archive, images):
    return packet.replay(archive, FILES, lambda folder: history(folder, images))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--check", type=Path, help="compare against a saved panel history report")
    args = parser.parse_args()
    try:
        result = replay(args.archive, args.images.read_text())
        if args.check:
            require(result == json.loads(args.check.read_text()), "panel history differs")
            print(f"Verified {result['polls']} polls and {len(result['failures'])} failure runs.")
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot verify panel history. {error}")
