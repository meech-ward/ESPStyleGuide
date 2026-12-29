#!/usr/bin/env python3
"""Replay a completed pair.py UDP exercise offline. Timestamps are USB host observations."""

import argparse
from collections import deque
import json
from math import ceil
from pathlib import Path
import re
from statistics import median
import sys


CASES = ("short", "steady", "restart", "wrong")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


class Pair:
    """Check the common pair.py USB transcript around one transport exercise."""

    def __init__(self, log, images):
        self.images = images
        require(log.endswith("\n"), "Incomplete final line")
        # USB reads from the two boards may interleave, even for a single packet.
        # Preserve each board's order and use line numbers for runner actions.
        self.queues = {role: deque() for role in ("ap", "station", "test")}
        self.times = [0]
        for i, row in enumerate(log.split("\n")[:-1], 1):
            m = re.fullmatch(r"(0|[1-9][0-9]*) (ap|station|test) ([ -~]+)", row)
            require(m and int(m[1]) >= self.times[-1], f"Malformed row or clock regression at line {i}")
            self.times.append(int(m[1]))
            self.queues[m[2]].append((i, m[3]))

    def take(self, role, pattern):
        require(self.queues[role], f"Missing {role} {pattern}")
        line, event = self.queues[role].popleft()
        match = re.fullmatch(pattern, event, re.ASCII)
        require(match, f"Expected {role} {pattern} at line {line}")
        return line, match

    def boot(self, role):
        board = self.images["plus" if role == "ap" else "sense"]
        elf = board["elf"]
        require(board["role"] == role and re.fullmatch("[0-9a-f]{64}", elf), "Invalid image")
        reset, _ = self.take(role, "RESET")
        self.take(role, f"LINK boot role={role} elf={elf}")
        self.take(role, "LINK country=US channels=48")
        self.take(role, r"LINK chip=0x00000306 fw=2\.1\.1 lib=2\.14\.3")
        self.take(role, "LINK initialized country=US channels=25,27,26 max_dbm=5 provisioned=0")
        ready, _ = self.take(role, f"WIFI READY role={role} elf={elf}")
        return reset, ready

    def start(self):
        ap, ready_ap = self.boot("ap")
        sta, ready_sta = self.boot("station")
        start, _ = self.take("ap", "TEST join")
        require((ap, sta) == (1, 2) and start == max(ready_ap, ready_sta) + 1, "Startup order")
        self.started = start
        return start

    def finish(self, last, deadline_s=135):
        complete, _ = self.take("test", "complete")
        require(complete == last + 1, "Unexpected completion")
        require(self.times[complete] - self.times[self.started] <= deadline_s * 1_000_000,
                "Exercise deadline exceeded")
        sta, ready_sta = self.boot("station")
        ap, ready_ap = self.boot("ap")
        idle, _ = self.take("test", "idle")
        done, _ = self.take("test", "done")
        require(sta == complete + 1 and ap == sta + 1 and idle == max(ready_sta, ready_ap) + 1
                and done == idle + 1 and not any(self.queues.values()), "Incomplete cleanup or extra rows")


def check(log, case, rounds, images):
    require(case in CASES and 1 <= rounds <= 25, "Invalid case or round count")
    pair = Pair(log, images)
    pair.start()
    restarting = case == "restart"
    echoes = {}
    for epoch in range(2 if restarting else 1):
        if epoch:
            reset, _ = pair.boot("ap")
            rejoin, _ = pair.take("ap", "TEST rejoin")
            require(pair.times[rejoin] - pair.times[reset] > 8_000_000, "AP restarted too soon")
        pair.take("ap", r"LINK up=1 ms=[1-9]\d*")
        ip, _ = pair.take("ap", r"WIFI ip=192\.0\.2\.1")
        if not epoch:
            action = "wrong" if case == "wrong" else "join"
            join, _ = pair.take("station", f"TEST {action}")
            require(join == ip + 1, "Station must start when AP reports its IP")
            if case == "wrong":
                retry_reset, _ = pair.boot("station")
                require(pair.times[retry_reset] - pair.times[join] > 8_000_000, "Wrong-key window too short")
                join, _ = pair.take("station", "TEST retry")
        pair.take("ap", "UDP READY")
        while pair.queues["ap"] and pair.queues["ap"][0][1] != "RESET":
            line, echo = pair.take("ap", r"UDP ECHO run=(\d+) seq=([1-9]\d*)")
            require(line > join, "Echo before correct credentials")
            key = echo[1], int(echo[2])
            require(key not in echoes, f"Duplicate echo {key}")
            echoes[key] = epoch

    _, up = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
    pair.take("station", r"WIFI ip=192\.0\.2\.2")
    runs = set()
    matches = []
    sent_keys = set()
    for burst in range(1, rounds + 1):
        if restarting and burst == 3:
            lost_line, down = pair.take("station", r"LINK up=0 ms=([1-9]\d*)")
            back_line, back = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
            require(lost_line > reset and back_line > rejoin and int(up[1]) < int(down[1]) < int(back[1]),
                    "Missing station outage or recovery")
        _, m = pair.take("station", r"UDP START run=(0|[1-9]\d*) count=20 timeout_ms=750 gap_ms=100")
        run = m[1]
        require(int(run) <= 0xffffffff and run not in runs, "Bad or reused run ID")
        runs.add(run)
        sent = matched = ignored = errors = last_error = 0
        for seq in range(1, 21):
            line, reply = pair.take(
                "station", f"UDP REPLY run={run} seq={seq} "
                r"state=(ok|timeout|send|receive) elapsed_us=(\d+) ignored=(\d+) error=(\d+)")
            state = reply[1]
            elapsed, drops, error = map(int, reply.groups()[1:])
            require(bool(error) == (state in ("send", "receive")), f"Invalid errno at line {line}")
            require(state != "send" or not drops, f"Receive count after failed send at line {line}")
            require(state != "timeout" or elapsed >= 750_000, f"Early timeout at line {line}")
            require(state != "ok" or elapsed < 750_000, f"Late match at line {line}")
            key = run, seq
            if state != "send":
                sent_keys.add(key)
                sent += 1
            if state == "ok":
                epoch = int(restarting and line > reset)
                require(not epoch or line > rejoin, "Matched reply during AP outage")
                require(echoes.get(key) == epoch, f"Missing matching AP echo for {key}")
                matched += 1
                matches.append(line)
            if restarting and burst == 2 and seq == 5:
                require(state == "ok" and reset == line + 1, "Wrong AP restart trigger")
            ignored += drops
            if error:
                errors += 1
                last_error = error
        pair.take("station", f"UDP END run={run} sent={sent} matched={matched} lost={sent - matched} "
                  f"ignored={ignored} errors={errors} error={last_error}")
        last, _ = pair.take("station", rf"LINK matched={matched} stack=[1-9]\d* free=[1-9]\d*")

    # A successful echo send can still be lost before the station receives it.
    require(echoes.keys() <= sent_keys, "AP echoed an unsent request")
    require(matches, "No verified replies")
    if restarting:
        require(rounds >= 2 and matches[-1] > rejoin, "No recovery after AP restart")
    pair.finish(last, 35 if case == "short" else 135)
    return len(sent_keys), len(echoes), len(matches)


def timing(log, case):
    """Summarize a validated log. Round trips and recovery have different clocks."""
    elapsed = sorted(int(us) for us in re.findall(r"state=ok elapsed_us=(\d+)", log))
    p95 = elapsed[ceil(len(elapsed) * 0.95) - 1]
    result = f"median_us={median(elapsed)} p95_us={p95} max_us={max(elapsed)}"
    if case == "restart":
        reset = [int(t) for t in re.findall(r"^(\d+) ap RESET$", log, re.M)][1]
        ready = [int(t) for t in re.findall(r"^(\d+) ap UDP READY$", log, re.M)][1]
        reply = next(int(row.split()[0]) for row in log.splitlines()
                     if " state=ok " in row and int(row.split()[0]) > reset)
        result += f" from_reset_us={reply - reset} from_ready_us={reply - ready}"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--images", type=Path, required=True)
    args = parser.parse_args()
    try:
        log = args.log.read_text(encoding="ascii")
        result = check(log, args.case, args.rounds, json.loads(args.images.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"{args.log} failed replay: {error}")
    sent, echoed, matched = result
    print(f"{args.case} UDP rounds={args.rounds} sent={sent} echoed={echoed} matched={matched}", timing(log, args.case))
