"""Six HOLDs on a freshly flashed timing C6 before Wi-Fi provisioning."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import subprocess
import sys
import time

if __name__ != "longble":
    HERE = Path(__file__).resolve().parent
    EXAMPLES = HERE.parents[2]
    sys.path[1:1] = [str(HERE.parent), str(EXAMPLES / "Control/Ble")]
    from relay import check, public, healthy, TrialError

C6 = "e7e612372bd7fea7616e23774b867100e22d6ffe23c249fc8f61f1338a346877"
S3 = "d027c2fedb1f9e9c59e08622828b4ad805c0f70b6b7ed62f4e43eba2b71d8b98"
READY = f"WIFI READY target=esp32c6 app=connected_light elf={C6}"
IDENTITY = f"BLE role=central id=sense sdk=v6.1.1 elf={S3} "


def exercise(events, send, arm, elapsed):
    arm(12)
    stage = "boot"
    name = None
    count = 0
    tag = joined = left = done = False
    for role, line in events:
        if stage == "boot" and elapsed() < 1250:
            continue  # Drain startup fragments, preserving them in the transcript.
        if role == "C6":
            if line.startswith("LIGHT local "):
                found = re.fullmatch(r"LIGHT local peer=([0-9a-f]{8})", line)
                check(found and (not name or name == found[1]), "C6 peer changed")
                name, tag = found[1], True
                continue
            if line.startswith("WIFI READY"):
                check(line == READY, "C6 image mismatch")
                if tag and stage == "tail":
                    return name
                if tag and stage == "boot":
                    send("HELLO")
                    stage = "hello"
                    arm(6)
                tag = False
                continue
            if stage == "boot" and (not name or line == "LIGHT BLE sync"):
                continue  # Preserve any initial partial line or ROM output.
            if line == f"LIGHT BLE connected session={count}":
                check(stage == "hold" and not joined, "unexpected C6 connection")
                joined = True
            elif line == f"LIGHT BLE left session={count}":
                check(joined and not left, "unexpected C6 departure")
                left = True
            else:
                check(healthy(role, line) and not line.startswith(("WIFI ", "LIGHT ", "WS ", "E (")),
                      "unexpected C6 event")
        else:
            check(role == "S3", "unknown device")
            if line.startswith("BLE "):
                check(line.startswith(IDENTITY), "Sense image mismatch")
                if stage == "hello":
                    stage = "next"
            elif stage != "boot":
                check(healthy(role, line) and stage == "hold" and not done, "unexpected Sense event")
                done = line == "END PASS"
        if stage == "hold" and done and left:
            if count == 6:
                stage, tag = "tail", False
                arm(6)
                continue
            stage = "next"
        if stage == "next":
            count += 1
            joined = left = done = False
            send("HOLD " + name)
            stage = "hold"
            arm(50)
    raise TrialError("missing final readiness pair")


def capture():
    import fcntl
    import serial
    import signal

    def timeout(*_):
        raise TrialError("board deadline expired")

    tags = json.loads(sys.stdin.buffer.readline())
    signal.signal(signal.SIGALRM, timeout)
    with ExitStack() as stack:
        for tag in sorted(tags.values()):
            lock = stack.enter_context((Path.home() / "esp-bench" / (tag + ".lock")).open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ports = {role: stack.enter_context(serial.Serial(str(locate(tag)), 115200, timeout=0,
                                          write_timeout=2, exclusive=True)) for role, tag in tags.items()}
        start = time.monotonic_ns()

        def emit(role, line):
            print((time.monotonic_ns() - start) // 1_000_000, role, line, flush=True)

        def send(line):
            emit(">S3", line)
            wire = ("\n" + line + "\n").encode("ascii")
            check(ports["S3"].write(wire) == len(wire), "short write")

        def events():
            for role, line in lines(ports, time.monotonic() + 325):
                check(line is not None, "USB closed")
                if line:
                    emit(role, public(line))
                    yield role, line

        exercise(events(), send, signal.alarm, lambda: (time.monotonic_ns() - start) // 1_000_000)
        signal.alarm(0)
        emit("TEST", "PASS holds=6")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("host", "c6", "sense"):
        parser.add_argument("--" + option, required=True)
    args = parser.parse_args()
    tags = {"C6": args.c6, "S3": args.sense}
    check(len(set(tags.values())) == 2 and all(re.fullmatch("[0-9a-f]{16}", s) for s in tags.values()),
          "select two distinct USB devices")
    check(re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", args.host), "invalid host")
    sources = [EXAMPLES / "Bench/bench.py", HERE.parent / "relay.py", Path(__file__)]
    code = b"\n".join(p.read_bytes() for p in sources)
    command = ("~/esp-bench/.venv/bin/python -u -c 'import sys; "
               f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"longble\"}})'")
    return subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=6",
                           "-oServerAliveInterval=15", "-oServerAliveCountMax=4", args.host, command],
                          input=code + json.dumps(tags).encode() + b"\n", timeout=360).returncode


if __name__ == "longble":
    try:
        capture()
    except TrialError as error:
        sys.exit("TEST FAIL " + str(error))
    except Exception as error:
        sys.exit("TEST FAIL " + type(error).__name__)
elif __name__ == "__main__":
    try:
        raise SystemExit(run())
    except TrialError as error:
        raise SystemExit(str(error))
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit("TEST FAIL host unavailable or trial timed out")
