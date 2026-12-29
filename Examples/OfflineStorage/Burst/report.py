"""Verify a 192-reading HTTPS burst against the receiver and its SQLite export."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "RoomMonitor"))
from Trial.report import require, stats

ORDER = ("fresh", "reuse", "reuse", "fresh")
SIZE = 12
CYCLE = SIZE * len(ORDER)
COUNT = 4 * CYCLE
COST = re.compile(r"us=([1-9]\d*) heap=([1-9]\d*) low=([1-9]\d*) stack=([1-9]\d*)")


class Put(NamedTuple):
    seq: int
    mode: str
    connects: int
    kept: bool
    failed: bool
    us: int
    heap: int
    low: int
    stack: int


def monitor(lines, elf, lose_at):
    require(len(lines) == 3 + COUNT + int(lose_at is not None), "wrong number of monitor rows")
    require(lines[0] == f"WIFI READY target=esp32c6 app=burst elf={elf}", "wrong firmware")
    header = re.fullmatch(r"BURST boot=([0-9a-f]{16}) groups=16 size=12", lines[1])
    require(header and int(header[1], 16), "bad boot or schedule")
    require(lines[-1] == "BURST PASS", "missing successful completion")
    puts = []
    carried = False
    for seq in range(1, COUNT + 1):
        mode = ORDER[(seq - 1) % CYCLE // SIZE]
        for attempt in range(1, 3 if seq == lose_at else 2):
            # Only transport is retried by this firmware. No raw IDF error is logged.
            failed = seq == lose_at and attempt == 1
            kept = mode == "reuse" and seq % SIZE != 0 and not failed
            connects = int(not carried)
            result = "transport" if failed else "ack"
            prefix = (f"PUT seq={seq} attempt={attempt} mode={mode} carried={int(carried)} "
                      f"connects={connects} kept={int(kept)} result={result} ")
            line = lines[len(puts) + 2]
            require(line.startswith(prefix), f"expected {prefix.strip()} at monitor line {len(puts) + 3}")
            row = COST.fullmatch(line, len(prefix))
            require(row, f"bad measurements for sequence {seq}")
            us, heap, low, stack = map(int, row.groups())
            require(us < 2**63 and low <= heap < 2**32 and stack <= 12288, f"out of range at {seq}")
            require(not puts or (low <= puts[-1].low and stack <= puts[-1].stack),
                    f"running minimum increased at {seq}")
            puts.append(Put(seq, mode, connects, kept, failed, us, heap, low, stack))
            carried = kept
    return header[1], puts


def receiver(lines, rows, boot, puts):
    require(len(rows) == COUNT + 1 and rows[0] == "boot,sequence,time_ms,ppm,temp_mc,rh_milli",
            "wrong SQLite export size or header")
    for seq, row in enumerate(rows[1:], 1):
        require(row == f"{boot},{seq},{5000 * seq},{400 + seq},21000,42000",
                f"wrong stored key, order or body at {seq}")

    events = iter(lines)
    require(next(events, None) == "READY port=8443", "wrong receiver startup")
    session = index = stored = 0
    recovery = None
    for put in puts:
        session += put.connects
        index = 1 if put.connects else index + 1
        key = f"boot={boot} seq={put.seq}"
        require(next(events, None) == f"SESSION id={session} index={index} {key}",
                f"receiver disagrees on session {session} request {index} for {key}")
        repeat = put.seq == stored
        effect = "repeat" if repeat else "stored"
        require(next(events, None) == f"ARCHIVE {key} effect={effect}", f"expected {effect} for {key}")
        if repeat:
            recovery.update(repeat_session=session, repeat_ack_us=put.us)
        else:
            stored += 1
        if put.failed:
            require(next(events, None) == "ARCHIVE no_reply_after_commit", f"missing lost reply for {key}")
            recovery = dict(seq=put.seq, mode=put.mode, stored_session=session, stored_index=index,
                            failed_us=put.us, scheduled_backoff_ms=500)
    require(next(events, None) is None, "extra receiver rows")
    return dict(sessions=session, stored=stored, repeats=len(puts) - stored, recovery=recovery)


def costs(puts):
    # Charge both attempts to the same scheduled reading. vTaskDelay and
    # logging are outside the firmware's timer, so this is not elapsed time.
    by_seq = Counter()
    for put in puts:
        by_seq[put.seq] += put.us
    return dict(readings=len(by_seq), attempts=len(puts), connects=sum(p.connects for p in puts),
                total_request_us=sum(by_seq.values()), reading_us=stats(list(by_seq.values())))


def policy(puts):
    ack = [p for p in puts if not p.failed]
    return dict(**costs(puts), attempt_us=stats([p.us for p in puts]),
                failed_us=stats([p.us for p in puts if p.failed]),
                ack_us=stats([p.us for p in ack]),
                new_ack_us=stats([p.us for p in ack if p.connects]),
                established_ack_us=stats([p.us for p in ack if not p.connects]),
                internal_heap_after_put_bytes=stats([p.heap for p in puts]),
                internal_heap_when_kept_bytes=stats([p.heap for p in puts if p.kept]))


def compare(puts):
    # Four balanced pairs of 24 readings per policy. Keep both middle
    # blocks visible, since each begins on a separate connection.
    cycles = []
    for start in range(0, COUNT, CYCLE):
        group = [p for p in puts if start < p.seq <= start + CYCLE]
        blocks = []
        for first in range(start + 1, start + CYCLE, SIZE):
            block = [p for p in group if first <= p.seq < first + SIZE]
            blocks.append(dict(first=first, mode=block[0].mode, **costs(block)))
        fresh, reuse = (costs([p for p in group if p.mode == mode]) for mode in ("fresh", "reuse"))
        delta = dict(total_request_us=reuse["total_request_us"] - fresh["total_request_us"])
        for key in ("median", "p95"):
            delta[key + "_reading_us"] = reuse["reading_us"][key] - fresh["reading_us"][key]
        cycles.append(dict(cycle=len(cycles) + 1, blocks=blocks, reuse_minus_fresh=delta))
    paired = {key: stats([c["reuse_minus_fresh"][key] for c in cycles]) for key in cycles[0]["reuse_minus_fresh"]}
    return dict(cycles=cycles, paired_reuse_minus_fresh=paired)


def report(folder, elf, lose_at=None):
    require(re.fullmatch(r"[a-f0-9]{64}", elf), "expected a lowercase ELF SHA-256 digest")
    require(lose_at is None or (type(lose_at) is int and 1 <= lose_at <= COUNT), "loss outside the burst")
    digest = sha256()

    def read(name):
        data = (Path(folder) / name).read_bytes()
        digest.update(f"{name} {len(data)}\n".encode())
        digest.update(data)
        return data.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")

    boot, puts = monitor(read("monitor.txt"), elf, lose_at)
    server = receiver(read("server.txt"), read("readings.csv"), boot, puts)
    return dict(capture_sha256=digest.hexdigest(), elf=elf, boot=boot, receiver=server,
                minimum_internal_heap_bytes=puts[-1].low, minimum_main_stack_bytes=puts[-1].stack,
                fresh=policy([p for p in puts if p.mode == "fresh"]),
                reuse=policy([p for p in puts if p.mode == "reuse"]), **compare(puts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--lose-at", type=int, help="sequence whose first reply was deliberately dropped")
    parser.add_argument("--check", type=Path, help="verify the complete saved report and raw capture digest")
    args = parser.parse_args()
    try:
        result = report(args.folder, args.elf, args.lose_at)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "report or raw capture changed")
            print(f"Verified {COUNT} stored readings across {result['receiver']['sessions']} HTTPS sessions.")
        else:
            print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        raise SystemExit(f"Cannot verify burst. {error}")
