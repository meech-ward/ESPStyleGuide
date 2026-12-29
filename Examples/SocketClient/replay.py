"""Reconcile the archived serial and independent peer observations."""
from hashlib import sha256
from pathlib import Path
import re

from peer import require

HERE = Path(__file__).resolve().parent / "results"
FLASH = "FLASH verified elf=0624d1149a47ce7d0af6a546c24064409f7f4f5f27e415b8205ec77e15608df5"
RESOURCES = r"heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)"
STOPS = (("size", "size"), ("aggregate", "size"), ("binary", "kind"), ("order", "order"),
         ("alphabet", "alphabet"), ("empty", "empty"), ("incomplete", "incomplete"), ("stall", "stall"))
DELAYS = (500, 1000, 2000, 4000, 4000)
ROUNDS = {"first": 12, "steady": 40, "rejoin": 12}
# Observations from these runs only. The Pi and the board timestamp different
# points in each attempted upgrade. Neither set is a general scheduling bound.
RETRIES = {
    "first": [510, 1012, 2009, 4033, 4005],
    "steady": [509, 1011, 2013, 4017, 4021],
    "rejoin": [510, 1012, 2008, 4063, 4007],
}
# Lowest sampled free bytes, minimum since boot, largest block and owner stack.
LOWS = {
    "first": (317128, 311616, 294912, 4848),
    "steady": (313848, 306836, 294912, 4848),
    "rejoin": (313692, 306836, 294912, 4848),
}


def resources(match, previous):
    heap, low, largest, stack = map(int, match.groups()[-4:])
    require(0 < low <= heap <= 512 * 1024 and 0 < largest <= heap and 0 < stack <= 6144,
            "resource counters")
    require(not previous or stack <= previous[-1][3], "stack margin increased")
    require(not previous or low <= previous[-1][1], "heap minimum increased")
    previous.append((heap, low, largest, stack))


def peer_capture(name, text):
    """The peer confirms receipt. It cannot observe the client's reason for closing."""
    lines = iter(text.splitlines())
    rounds = ROUNDS[name]
    drop = name != "steady"
    offset = 51 if name == "rejoin" else 0
    readings = []
    intervals = []

    def expect(line):
        require(next(lines, None) == line, f"expected {line}")

    def info():
        result = re.fullmatch(rf"INFO session={offset + len(readings) + 1} {RESOURCES}", next(lines, ""))
        require(result, "missing peer status or unexpected reconnect")
        resources(result, readings)

    expect(f"READY port=8123 rounds={rounds} drop={int(drop)}")
    info()
    expect("EXCHANGE fragments=3 interleaved_ping=ok order=ok split_bytes=128 joined=2")
    expect("ABORT partial=confirmed")
    for delay in DELAYS:
        m = re.fullmatch(rf"RETRY planned_ms={delay} observed_ms=(\d+)", next(lines, ""))
        require(m and delay <= int(m[1]) <= delay + 100, "interval outside captured retry range")
        intervals.append(int(m[1]))
    require(intervals == RETRIES[name], "recorded peer retry spacing changed")
    info()
    expect("REJOIN old=STALE fresh=ok close=ok")
    for case, _ in STOPS:
        info()
        expect(f"ENDED case={case}")
    info()
    expect("SILENCE pong=ok wrong=expired")
    if drop:
        info()
        expect("DROP NOW")
        if name == "first":
            # The abandoned run really did time out reading the next frame.
            expect("Traceback (most recent call last):")
            frames = [
                (271, "<module>", "run(server, args.rounds, args.drop)"),
                (248, "run", "client.text(timeout=40)"),
                (80, "text", "code, value = self._next(timeout)"),
                (74, "_next", "code, data = self._receive(end)"),
                (57, "_receive", "first, length = self._read(2, end)"),
                (50, "_read", "chunk = self.sock.recv(size - len(data))"),
            ]
            for number, function, source in frames:
                expect(f'  File "peer.py", line {number}, in {function}')
                expect("    " + source)
                if function != "_read":
                    require(re.fullmatch(r" +~+\^+", next(lines, "")), "unexpected traceback")
            expect("TimeoutError: timed out")
            expect(None)
            return readings, intervals
        info()
        expect("DROP previous=replacement recovery=ok")
    for i in range(1, rounds + 1):
        info()
        expect(f"STEADY round={i} replies=20 close=ok")
    expect(f"PASS sessions={len(readings)} steady={rounds*20}")
    require(next(lines, None) is None, "peer events after PASS")
    return readings, intervals


def board_capture(name, text, peer):
    """Match each captured attempt with its terminal reason, counters and backoff."""
    events = iter(text.splitlines())
    last_ms = 0

    def expect(row):
        actual = next(events, None)
        require(actual == row, f"expected {row}, saw {actual}")

    def sdk(message):
        nonlocal last_ms
        raw = next(events, "")
        match = re.fullmatch(r"E \((\d+)\) " + re.escape(message), raw)
        require(match and int(match[1]) >= last_ms, f"expected SDK {message}, saw {raw}")
        last_ms = int(match[1])
        return last_ms

    def connection_error(reason, code=32772):
        sdk("esp-tls: [sock=54] " + reason)
        sdk(f"transport_base: Failed to open a new connection: {code}")
        sdk("transport_ws: Error connecting to host <IPv4>:8123")

    def stop():
        expect("# USB stop")
        expect("WIFI source=ok")

    expect("# same boot as steady " + FLASH if name == "rejoin" else FLASH)
    expect("# USB start")
    expect("WIFI source=ok")
    samples = []
    attempt = 62 if name == "rejoin" else 0
    offset = 51 if name == "rejoin" else 0

    def ended(session, reason, replies, delay=250, connected=True):
        nonlocal attempt
        if connected:
            expect(f"WS connected session={offset + session}")
            if session == 1:
                sdk("transport_ws: Error read data(-1)")
        attempt += 1
        prefix = f"WS end attempt={attempt} session={offset + session} reason={reason} replies={replies} delay_ms={delay}"
        m = re.fullmatch(prefix + " " + RESOURCES, next(events, ""))
        require(m, f"expected {prefix}")
        resources(m, samples)
        if connected:
            for index in (1, 3):
                require(samples[-1][index] <= peer[session-1][index], "minimum increased after INFO")

    ended(1, "read", 7)
    refused = []
    for delay in (*DELAYS, 4000):
        refused.append(sdk("transport_ws: Sec-WebSocket-Accept not found"))
        ended(1, "connect", 0, delay, False)
    # Compare *intervals*, never timestamps from separate clocks.
    for start, end, observed in zip(refused, refused[1:], RETRIES[name]):
        require(abs(end - start - observed) <= 10, "retry spacing disagrees with Pi")
    ended(2, "close", 3)
    # Capturing DROP required releasing and reopening the USB console.
    # Require the exact surviving prefix on both interrupted runs.
    cases = {"first": 7, "steady": 8, "rejoin": 6}[name]
    for i, (_, reason) in enumerate(STOPS[:cases], 3):
        ended(i, reason, 1)
    if name != "steady":
        if name == "rejoin":
            expect("WS connected session=60")
        # Across the USB gap, the Pi saw the start of 12 (63 in rejoin).
        attempt = 17 if name == "first" else 79
        expect("# USB drop")
        expect("WIFI disconnected reason=8 rssi=-64")
        expect("WIFI drop=ESP_OK")
        sdk("transport_base: tcp_read error, errno=Software caused connection abort")
        sdk("transport_ws: Error read data(-2)")
        ended(12, "read", 1, connected=False)
        for delay in DELAYS[:3]:
            connection_error("connect() error: Host is unreachable")
            ended(12, "connect", 0, delay, False)
        expect("WIFI ip=<IPv4>")

    if name == "first":
        for _ in range(2):
            sdk("transport_ws: Error read response for Upgrade header")
            ended(12, "connect", 0, 4000, False)
        connection_error("select() timeout", 32774)
        ended(12, "connect", 0, 4000, False)
        sdk("esp-tls: [sock=54] select() timeout")
        stop()
    else:
        if name == "steady":
            ended(11, "silence", 1)
        else:
            ended(13, "close", 2)
        for session in range(12 if name == "steady" else 14, len(peer) + 1):
            ended(session, "close", 21)
        # After PASS the listener exited. In rejoin an in-flight attempt
        # finished after the USB command acknowledged the pause.
        for index, delay in enumerate(DELAYS if name == "steady" else DELAYS[:4]):
            if name == "rejoin" and index == 3:
                stop()
            connection_error("delayed connect error: Connection reset by peer")
            ended(len(peer), "connect", 0, delay, False)
        if name == "steady":
            stop()
    expect(None)
    return samples


def checked(name, board, peer):
    readings, intervals = peer_capture(name, peer)
    samples = board_capture(name, board, readings)
    require(tuple(map(min, zip(*(readings + samples)))) == LOWS[name], "resource minima changed")
    if name == "steady":
        require(readings[0][0] == 319036 and all(row[0] == 315856 for row in readings[-20:]),
                "changed initial heap or final 20-session plateau")
    return readings, samples, intervals


def archived(name):
    files = [HERE / f"{name}-{source}.txt" for source in ("board", "peer")]
    return tuple(path.read_text() for path in files)


def idle_capture(text):
    rows = text.splitlines()
    require(len(rows) == 3 and rows[0] == "# after rejoin, capture file interval_s=132", "idle samples")
    samples = []
    for row in rows[1:]:
        match = re.fullmatch(r"WIFI status=ESP_OK rssi=(-\d+) heap=(\d+) stack=(\d+)", row)
        require(match, "missing idle STATUS")
        samples.append(tuple(map(int, match.groups())))
    require(samples == [(-66, 317524, 3156), (-67, 320748, 3156)], "changed idle observations")
    return samples[1][1] - samples[0][1]


def verify_archive():
    # Pin the exact timings, diagnostic lines and resource figures of these
    # historical runs separately from the application-level checks above.
    expected = {f"results/{name}-{source}.txt" for name in ROUNDS for source in ("peer", "board")}
    expected.add("results/idle.txt")
    for line in (HERE / "SHA256SUMS").read_text().splitlines():
        digest, relative = line.split("  ", 1)
        require(relative in expected, "unknown or duplicate file")
        expected.remove(relative)
        data = (HERE.parent / relative).read_bytes()
        require(sha256(data).hexdigest() == digest, f"changed recording {relative}")
    require(not expected, "missing digest")


if __name__ == "__main__":
    verify_archive()
    for name in ROUNDS:
        board, peer = archived(name)
        rows, samples, intervals = checked(name, board, peer)
        print(f"{name} sessions={len(rows)} recorded_ends={len(samples)} "
              f"minimum={min(row[1] for row in rows + samples)} "
              f"largest_low={min(row[2] for row in rows + samples)} "
              f"stack_low={min(row[3] for row in rows + samples)} "
              f"observed_retry_ms={intervals}")
    print("idle STATUS heap increase", idle_capture((HERE / "idle.txt").read_text()))
