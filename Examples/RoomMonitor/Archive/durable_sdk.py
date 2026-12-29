"""Drive check_sdk.py --durable with the Linux partition emulator and real TLS."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from threading import Thread
from time import monotonic_ns
from unittest.mock import patch

import serve

FIRST = "000000000000abc1"
SECOND = "000000000000abc2"
ROWS = [(FIRST, 1, 5000, 850, -1234, 65000),
        (FIRST, 2, 10000, 860, -1280, 66000),
        (SECOND, 1, 5300, 770, 21000, 42000)]


def stored(database):
    with closing(sqlite3.connect(database)) as db:
        return db.execute("SELECT boot,sequence,time_ms,ppm,temp_mc,rh_milli "
                          "FROM readings ORDER BY rowid").fetchall()


def request(row):
    boot, seq, time_ms, ppm, temp, humidity = row
    return f"/samples/{boot}/{seq}", f"{time_ms} {ppm} {temp} {humidity}\n".encode("ascii")


def capture(server, program, directory, mode):
    handshakes = []

    def on_client(sock, name, context):
        handshakes.append((monotonic_ns(), name, stored(server.database)))

    server.context.set_servername_callback(on_client)
    worker = Thread(target=server.serve_forever, args=(0.05,))
    # The refusal log has no reading ID. Observe the request before the real decoder runs.
    with patch.object(serve, "decode", wraps=serve.decode) as decode, redirect_stdout(StringIO()) as receiver:
        worker.start()
        try:
            result = subprocess.run([program], cwd=directory, env=dict(os.environ, ROOM_TRIAL=mode),
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=100 if mode == "repair" else 15)
        finally:
            server.shutdown()
            worker.join()

    if result.returncode or "Failed to post http_client event" in result.stdout:
        raise SystemExit(f"{mode} failed\n{receiver.getvalue()}{result.stdout}")

    # Preserve order within each stream. They have no common clock.
    lines = [f"BEGIN {mode}"]
    lines.extend(line for line in result.stdout.splitlines()
                 if line.startswith(("STORE ", "SEND ", "RETRY ", "RESULT ")))
    for tick, name, rows in handshakes:
        offset = (tick - handshakes[0][0]) // 1000
        lines.append(f"TLS offset_us={offset} sni={name} prior={rows!r}")
    for call in decode.call_args_list:
        path, body = call.args
        lines.append(f"PUT {path} {body!r}")
    lines.extend(receiver.getvalue().splitlines())
    lines.append(f"ROWS {stored(server.database)!r}")
    return lines


def expect(lines, pattern):
    line = next(lines, "")
    match = re.fullmatch(pattern, line)
    if not match:
        raise SystemExit(f"Expected {pattern}, got {line!r}")
    return match


def phase(lines, mode, expected, effects, *, puts, prior, count):
    expect(lines, f"BEGIN {mode}")
    events = [expect(lines, pattern)[0] for pattern in expected]
    offsets = []
    for n in prior:
        match = expect(lines, r"TLS offset_us=(\d+) sni=telemetry\.test prior=" + re.escape(repr(ROWS[:n])))
        offsets.append(int(match[1]))
    if offsets and (offsets[0] or offsets != sorted(set(offsets))):
        raise SystemExit(f"Unexpected {mode} handshake offsets {offsets}")
    for i in puts:
        path, body = request(ROWS[i])
        expect(lines, re.escape(f"PUT {path} {body!r}"))
    for effect in effects:
        expect(lines, effect)
    expect(lines, re.escape(f"ROWS {ROWS[:count]!r}"))

    if mode == "repair":
        waited = int(re.search(r"waited_us=(\d+)", "\n".join(events))[1])
        gap = offsets[1] / 1_000_000
        if not 59 <= waited / 1_000_000 <= 90 or gap < 59 or abs(gap - waited / 1_000_000) > 3:
            raise SystemExit(f"Unexpected repair delay {waited} us, TLS handshakes {gap:.3f} s apart")
        print(f"repair waited_us={waited} handshake_gap_s={gap:.3f}")
    print(f"{mode} {events[-1]} connections={len(offsets)} rows={count}", flush=True)


def check(server, directory, output):
    with (directory / "flash.bin").open("xb") as flash:
        flash.write(b"\xff" * 0x400000)
        flash.seek(0x8000)
        flash.write((output / "partition_table/partition-table.bin").read_bytes())

    program = output / "room_tls.elf"
    lines = [f"durable elf_sha256={sha256(program.read_bytes()).hexdigest()}"]
    lines.extend(capture(server, program, directory, "repair"))
    # The first injection is spent and the server thread has joined.
    server.lose_first_ack = True
    for mode in ("lost", "resume", "empty"):
        lines.extend(capture(server, program, directory, mode))

    path = output / "durable-sdk.txt"
    path.write_text("\n".join(lines) + "\n")
    print(f"Capture saved to {path}", flush=True)
    verify(path)


def verify(path):
    lines = iter(path.read_text().splitlines())
    print(expect(lines, r"durable elf_sha256=[0-9a-f]{64}")[0], flush=True)
    timed = r" us=\d+ stack=\d+"
    blank = "STORE ready depth=0 capacity=3969"
    phase(lines, "repair", [
        blank,
        f"STORE saved boot={FIRST} seq=1 depth=1" + timed,
        f"SEND boot={FIRST} seq=1 result=refused" + timed,
        f"STORE saved boot={FIRST} seq=2 depth=2" + timed,
        rf"RETRY boot={FIRST} seq=1 waited_us=\d+",
        f"SEND boot={FIRST} seq=1 result=ack" + timed,
        f"STORE released boot={FIRST} seq=1 depth=1" + timed,
        f"SEND boot={FIRST} seq=2 result=ack" + timed,
        f"STORE released boot={FIRST} seq=2 depth=0" + timed,
        "RESULT state=ready queued=0 sent=2 dropped=0 failed=1 retries=1",
    ], [
        "ARCHIVE injected_http=500",
        f"ARCHIVE boot={FIRST} seq=1 effect=stored",
        f"ARCHIVE boot={FIRST} seq=2 effect=stored",
    ], puts=[0, 0, 1], prior=[0, 0, 1], count=2)

    phase(lines, "lost", [
        blank,
        f"STORE saved boot={SECOND} seq=1 depth=1" + timed,
        f"SEND boot={SECOND} seq=1 result=transport" + timed,
        "RESULT state=transport queued=1 sent=0 dropped=0 failed=1 retries=0",
    ], [
        f"ARCHIVE boot={SECOND} seq=1 effect=stored",
        "ARCHIVE no_reply_after_commit",
    ], puts=[2], prior=[2], count=3)
    phase(lines, "resume", [
        "STORE ready depth=1 capacity=3969",
        f"SEND boot={SECOND} seq=1 result=ack" + timed,
        f"STORE released boot={SECOND} seq=1 depth=0" + timed,
        "RESULT state=ready queued=0 sent=1 dropped=0 failed=0 retries=0",
    ], [f"ARCHIVE boot={SECOND} seq=1 effect=repeat"], puts=[2], prior=[3], count=3)
    phase(lines, "empty", ["RESULT empty"], [], puts=[], prior=[], count=3)
    if next(lines, None) is not None:
        raise SystemExit("Unexpected events after empty reopen")


if __name__ == "__main__":
    verify(Path(__file__).with_name("durable-sdk.txt"))
