"""Reconcile the archived handoff trials across HTTP, WebSocket and BLE."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
from typing import NamedTuple

RESULTS = Path(__file__).resolve().parent / "results"
C6 = "e86615d1fe8d1640b999ea8108b88bbeb437ea8ac2ca346183ba2f270a1b66eb"
SENSE = "05c418fda6ed83062924e3308c6f969b3a040e62c3115620c539f282904b5c3d"
ROLES = ("peer", "c6", "sense")
PEER = "27a3f445"  # Temporary name assigned at boot.
MAPPED_C6 = "972b6614130f646b1b195a3f5b493f6a8c480fee836b7fd7d4eff0ea8c519468"
MAPPED_PEER = "3d172be4"


class Recording(NamedTuple):
    elf: str
    tag: str
    polls: int
    expiry_ms: int
    hold_expiries: int
    hold_age_ms: int
    retries: int


# The first two captures share a boot. The rebuilt C6 started fresh.
TRIALS = {
    "first": Recording(C6, PEER, 83, 253, 5, 251, 7),
    "barrier": Recording(C6, PEER, 94, 253, 9, 252, 7),
    "mapped": Recording(MAPPED_C6, MAPPED_PEER, 93, 254, 3, 251, 8),
}


class Hold(NamedTuple):
    connect_us: tuple       # scan/link, discovery
    responses_us: tuple     # minimum, median, maximum and total for 300 nonzero writes
    other_us: tuple         # two deliberate refusals, then the final zero command
    margins: tuple          # free, minimum, largest block, main and host stacks


# These are measured on the central. They are neither inter-receipt gaps on
# the peripheral nor a general bound on ATT latency.
HOLDS = {
    "first": Hold((253000, 179258), (19129, 39170.5, 134165, 12157906),
                  (28426, 73416, 28043), (285648, 285632, 245760, 4432, 3088)),
    "barrier": Hold((127145, 209294), (19146, 34220.5, 89215, 11849220),
                    (28382, 58436, 57949), (285648, 285616, 245760, 4432, 3088)),
    "mapped": Hold((127572, 194260), (19135, 39172.5, 84214, 12342438),
                   (58386, 43383, 57965), (285648, 285632, 245760, 4368, 3088)),
    "interrupt": Hold((167381, 179295), (19124, 34156, 104187, 11373233),
                      (58399, 28415, 57926), (285648, 285616, 245760, 4432, 3088)),
}

# Free heap range, low since boot, HTTP and socket stack minima, in bytes.
C6_MARGINS = {
    "first": (246012, 249648, 236356, 4424, 4704),
    "barrier": (245612, 249268, 235988, 4424, 4704),
    "mapped": (246436, 249336, 237736, 4424, 4768),
    "interrupt": (243732, 248448, 235880, 4424, 4704),
}


def require(value, detail):
    if not value:
        raise ValueError(detail)


def expect(rows, line):
    actual = next(rows, None)
    require(actual == line, f"expected {line}, saw {actual}")


def numbers(rows, pattern):
    line = next(rows, "")
    match = re.fullmatch(pattern, line)
    require(match, f"expected {pattern}, saw {line}")
    return tuple(map(int, match.groups()))


def resources(name, samples, http_stack):
    heap, low, largest, stack = zip(*samples)
    require((min(heap), max(heap), min(low), http_stack, min(stack)) == C6_MARGINS[name],
            "unexpected C6 heap or stack observations")
    require(set(largest) == {225280, 229376}, "unexpected C6 largest blocks")


def sense_resources(rows):
    return numbers(rows, rf"BLE role=central id=sense sdk=v6\.1\.1 elf={SENSE} free=(\d+) min=(\d+) "
                         r"largest=(\d+) app_stack_left=(\d+) host_stack_left=(\d+)")


def central(rows, drops, expiries, age, *, trial=None):
    setup = numbers(rows, r"CONNECTED scan_link_us=([1-9]\d*) discovery_us=([1-9]\d*)")

    def read(percent):
        expect(rows, f"READ percent={percent} on={int(bool(percent))} disconnects={drops} "
                     f"cutoffs=0 expiries={expiries} last_age_ms={age}")

    def write(seq, percent, status=0):
        elapsed, = numbers(rows, rf"WRITE seq={seq} percent={percent} bytes=5 att={status} "
                                 r"roundtrip_us=([1-9]\d*)")
        require(elapsed < 250000, "round trip exceeded the recorded hold's command lifetime")
        return elapsed

    read(0)
    times, other = [], []
    for seq in range(1, 301):
        times.append(write(seq, 60))
        if seq == 256:
            other.append(write(255, 0, 128))
            other.append(write(1, 0, 128))
            read(60)
    read(60)
    other.append(write(301, 0))
    read(0)
    margins = sense_resources(rows)
    measured = Hold(setup, (min(times), median(times), max(times), sum(times)), tuple(other), margins)
    if trial is None:
        require(measured in HOLDS.values(), "unrecognized central measurements")
    else:
        require(measured == HOLDS[trial], f"changed {trial} timing or Sense resources")
    expect(rows, "END PASS")
    expect(rows, None)
    return times


def checked(name, peer, c6, sense):
    pi, board, ble = (iter(text.splitlines()) for text in (peer, c6, sense))
    run = TRIALS[name]
    polls = run.polls
    barrier = name != "first"
    continued = name == "barrier"
    prefix = "# same image as first " if continued else ""
    expect(board, prefix + "FLASH verified elf=" + run.elf)
    expect(ble, prefix + "FLASH verified elf=" + SENSE)
    expect(board, "WIFI source=ok")
    expect(pi, "READY")
    # The failed trial's second connection sent no commands.
    if continued:
        web, local, drops, expires, age, attempt = 3, 2, 1, 5, 251, 10
        minimum, http_stack, ws_stack = 236356, 4424, 4704
    else:
        web, local, drops, expires, age, attempt = 1, 1, 0, 0, 0, 1
        minimum, http_stack, ws_stack = 512 * 1024, 6144, 6144

    def state(label, owner, session, percent=None):
        nonlocal minimum, http_stack
        row = next(pi, "")
        require(row.startswith(label + " "), f"missing {label}")
        payload = row[len(label)+1:]
        data = json.loads(payload)
        require(isinstance(data, dict) and json.dumps(data, separators=(",", ":")) == payload,
                f"malformed {label}")
        low, margin = data.get("minimum"), data.get("http_stack")
        require(type(low) is int and type(margin) is int and 0 < low <= minimum and
                0 < margin <= http_stack, f"{label} resource counters")
        minimum, http_stack = low, margin
        expected = dict(peer=run.tag, owner=owner, session=session, current=int(percent is not None),
                        percent=percent or 0, on=int(bool(percent)), expiries=expires, last_ms=age,
                        drops=drops, cutoffs=0, minimum=minimum, http_stack=http_stack)
        require(payload == json.dumps(expected, separators=(",", ":")), row)
        return data

    samples = []

    def ended(session, reason, replies, delay):
        nonlocal attempt, ws_stack
        heap, low, largest, margin = numbers(board,
            f"WS end attempt={attempt} session={session} reason={reason} replies={replies} "
            rf"delay_ms={delay} heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)")
        require(low == minimum <= heap and 0 < largest <= heap and 0 < margin <= ws_stack,
                f"C6 resources on attempt {attempt}")
        samples.append((heap, low, largest, margin))
        ws_stack = margin
        attempt += 1

    expect(board, f"WS connected session={web}")
    if barrier:
        expect(pi, "COMMAND READY FORMAT")
    state("START", "web", web)
    expect(pi, "COMMAND SET 1 101 RANGE")
    expect(pi, "COMMAND SET broken FORMAT")
    expect(pi, "DELAYED EXPIRED")
    expect(pi, "COMMAND SET 1 80 APPLIED")
    state("AFTER_SET", "web", web, 80)
    expect(pi, "COMMAND SET 1 0 ORDER")
    expires += 1
    age = run.expiry_ms
    state("AFTER_TIMEOUT", "web", web)
    expect(pi, "COMMAND SET 2 0 APPLIED")
    state("AFTER_ZERO", "web", web, 0)

    expect(pi, "HOLD " + run.tag)
    expect(board, f"LIGHT BLE connected session={local}")
    # Repeated SETs while the central starts can expire between polls.
    expires, age = run.hold_expiries, run.hold_age_ms
    state("LOCAL", "ble", local)
    for _ in range(polls // 10):
        state("LOCAL", "ble", local, 60)
    times = central(ble, drops, expires, age, trial=name)
    expect(board, f"LIGHT BLE left session={local}")
    drops += 1
    state("RELEASE", "idle", 0)
    seq, = numbers(pi, r"COMMAND SET (\d+) 90 STALE")
    require(seq >= 3 + polls, "missing writes during BLE")
    expect(pi, f"PREEMPTED polls={polls} refused={polls}")
    # Six initial replies, one for each SET from 3 through seq, and optional READY.
    ended(web, "close", 6 + seq - 2 + int(barrier), 250)
    expect(board, f"WS connected session={web + 1}")
    if barrier:
        expect(pi, "COMMAND READY FORMAT")
        state("REJOIN", "web", web + 1)
        expect(pi, "COMMAND SET 1 70 APPLIED")
        state("RESTORED", "web", web + 1, 70)
        expect(pi, "COMMAND SET 2 0 APPLIED")
        expect(pi, "PASS old writer rejected, new writer accepted")
        ended(web + 1, "close", 3, 250)
    else:
        idle = state("REJOIN", "idle", 0)
        expect(pi, f"ValueError: {idle}")
        ended(web + 1, "read", 0, 500)
    expect(pi, None)
    delay = 500 if barrier else 1000
    for _ in range(run.retries):
        ended(web + 1, "connect", 0, delay)
        delay = min(4000, delay * 2)
    expect(board, "WIFI source=ok")
    expect(board, None)
    resources(name, samples, http_stack)
    outcome = "restored" if barrier else "idle-before-callback"
    return (f"{name} rejoin={outcome} refused={polls}/{polls} accepted_60={len(times)} "
            f"median_us={median(times)} max_us={max(times)} minimum={minimum} "
            f"http_stack={http_stack} ws_stack={ws_stack}")


def archived(name):
    return tuple((RESULTS / f"{name}-{role}.txt").read_text() for role in ROLES)


def verify_archive():
    files = {f"results/{name}-{role}.txt" for name in TRIALS for role in ROLES}
    for line in (RESULTS / "trials.sha256").read_text().splitlines():
        digest, path = line.split("  ")
        require(path in files, "unknown or duplicate recording")
        files.remove(path)
        require(sha256((RESULTS.parent / path).read_bytes()).hexdigest() == digest, path)
    require(not files, "missing digest")


if __name__ == "__main__":
    verify_archive()
    for trial in TRIALS:
        print(checked(trial, *archived(trial)))
