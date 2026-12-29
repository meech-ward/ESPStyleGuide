"""Stop a Sense during BLE link setup and prove the worker can immediately watch again."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import sys
import time


def exercise(send, wait, mark, name, count, elf):
    def status():
        send("HELLO")
        wait(rf"BLE role=central id=sense sdk=\S+ elf={elf} ")
        return dict(token.split("=", 1) for token in wait("CENTRAL ").split()[1:])

    def stop():
        send("STOP")
        line = wait("STOPPED phase=idle ")
        return dict(token.split("=", 1) for token in line.split()[1:])

    def watch():
        send("WATCH " + name)
        wait("WATCH name=" + name + "$")
        return wait(r"SCAN attempt=\d+$").split("=")[1]

    initial = status()
    if initial["phase"] != "idle":
        raise RuntimeError("Stop the existing watch before starting this trial")
    hits = 0
    for trial in range(1, count * 3 + 1):
        mark(f"TRY n={trial}")
        attempt = watch()
        # USB round trips cannot establish controller timing. Confirm the
        # last observed phase AND whether success reached the worker first.
        until = time.monotonic() + 2
        while True:
            before = status()
            if before["phase"] != "scan" or time.monotonic() >= until:
                break
            time.sleep(0.004)
        after = stop()
        if after["drops"] != initial["drops"]:
            raise ValueError("Queue drop during cancellation")
        hit = (before["phase"] == "link" and before["attempts"] == after["attempts"] == attempt
               and before["links"] == after["links"])
        hits += hit
        mark(f"STOP_CHECK phase={before['phase']} hit={int(hit)} hits={hits}")

        # A STOPPED line on its own is insufficient. Reuse the single slot.
        fresh = watch()
        wait(rf"CONNECTED attempt={fresh}$")
        wait(rf"SUBSCRIBED attempt={fresh}$")
        wait(rf"AIR attempt={fresh} transport=read state=(WAITING|STALE|LIVE|SENSOR) ")
        final = stop()
        if final["drops"] != initial["drops"] or final["attempts"] != fresh:
            raise ValueError("Recovery dropped events or switched attempts")
        if any(int(final[key]) != int(after[key]) + 1 for key in ("links", "subscriptions", "reads")):
            raise ValueError("Expected one new link, subscription and read")
        if hits == count:
            state = status()
            if state["phase"] != "idle":
                raise ValueError("Sense remained active")
            mark(f"PASS trials={trial} hits={hits}")
            return
    raise RuntimeError(f"Insufficient link observations, {hits} of {count}")


def run_device():
    import fcntl
    import serial

    request = json.loads(sys.stdin.buffer.readline())
    tag = request["sense"]
    if not re.fullmatch("[0-9a-f]{16}", tag):
        raise ValueError("Invalid USB selector")
    with (Path.home() / "esp-bench" / (tag + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # The standard bench fragment supplies locate() on the USB host.
        with serial.Serial(str(locate(tag)), 115200, timeout=0.5, write_timeout=1, exclusive=True) as port:
            time.sleep(0.25)
            port.reset_input_buffer()
            begin = time.monotonic_ns()
            deadline = time.monotonic() + 60

            def emit(role, line):
                print((time.monotonic_ns() - begin) // 1_000_000, role, line, flush=True)

            started = False

            def send(line):
                nonlocal started
                started |= line.startswith("WATCH ")
                emit(">C", line)
                port.write(("\n" + line + "\n").encode("ascii"))

            def wait(pattern):
                until = min(deadline, time.monotonic() + 6)
                while time.monotonic() < until:
                    raw = port.read_until(size=600)
                    if not raw:
                        continue
                    if not raw.endswith(b"\n"):
                        raise ValueError("Truncated USB line")
                    line = raw.decode("ascii").strip()
                    if not line:
                        continue
                    emit("C", line)
                    if re.match(pattern, line):
                        return line
                    if line.startswith(("WATCH rejected", "COMMAND rejected", "RESET ", "RETRY ")):
                        raise RuntimeError(line)
                raise TimeoutError(f"Missing {pattern}")

            try:
                exercise(send, wait, lambda line: emit("TEST", line), request["name"],
                         request["count"], request["elf"])
            except Exception:
                if started:
                    send("STOP")
                raise


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--sense", required=True)
    parser.add_argument("--name", default="a17c0001")
    parser.add_argument("--count", type=int, default=15)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", args.host):
        parser.error("Invalid host")
    if not re.fullmatch("[0-9a-f]{8}", args.name) or not 1 <= args.count <= 30:
        parser.error("Use eight lower-case hex digits and 1 through 30 hits")
    here = Path(__file__).resolve().parent
    elf = hashlib.sha256((here / ".build/esp32s3/air_ble.elf").read_bytes()).hexdigest()
    code = (here.parent / "Bench/bench.py").read_bytes() + b"\n" + Path(__file__).read_bytes()
    request = dict(sense=args.sense, name=args.name, count=args.count, elf=elf)
    command = ("~/esp-bench/.venv/bin/python -u -c 'import sys; "
               f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"air_stop\"}})'")
    subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=6", args.host, command],
                   input=code + json.dumps(request).encode() + b"\n", timeout=75, check=True)


if __name__ == "air_stop":
    run_device()
elif __name__ == "__main__":
    run()
