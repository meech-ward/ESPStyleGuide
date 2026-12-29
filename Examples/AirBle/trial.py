"""Run both already-flashed BLE endpoints from the Linux bench. No Wi-Fi required."""
from contextlib import ExitStack
from pathlib import Path
import argparse
import json
import re
import secrets
import select
import subprocess
import sys
import time


def shutdown(send, wait):
    send("C", "STOP")
    wait("C", "STOPPED phase=idle")
    send("P", "PAUSE")
    wait("P", "AIR pause status=0")
    # STOPPED describes the subscriber only. A disconnect callback on the
    # publisher may arrive after PAUSE returns, so verify both endpoints.
    for _ in range(20):
        send("P", "HELLO")
        state = wait("P", "AIR stats ")
        if "active=0 connected=0 subscribed=0 busy=0 " in state:
            break
        time.sleep(0.05)
    else:
        raise TimeoutError("Publisher still busy")
    send("C", "HELLO")
    wait("C", "CENTRAL phase=idle ")


def exercise(send, wait, name):
    def status():
        send("P", "HELLO")
        wait("P", r"AIR stats ")
        send("C", "HELLO")
        wait("C", r"CENTRAL ")

    def latest(seq, state="LIVE", how="read"):
        wait("C", rf"AIR attempt=\d+ transport={how} state={state} .* seq={seq} ", 18)

    def watch():
        send("C", "WATCH " + name)

    def start():
        send("P", "START " + name)
        wait("P", "AIR start name=" + name + " status=0")

    status()
    watch()
    wait("C", r"RETRY .* stage=scan ")
    start()
    latest(0, "WAITING")
    watch()
    wait("C", "WATCH rejected=busy")
    send("P", "SAMPLE 8")
    wait("P", "AIR begin count=8 first=1")
    send("P", "SAMPLE 2")
    wait("P", "AIR refused")
    latest(1, how="notify")
    send("P", "DROP")
    latest(1)
    latest(2, how="notify")
    send("P", "PAUSE")
    wait("P", "AIR skip seq=4", 18)
    start()
    latest(4)
    for seq in range(5, 9):
        latest(seq, how="notify")
    wait("P", "AIR done count=8 offered=8 error=0")
    latest(8, "STALE", "timer")
    status()
    send("C", "STOP")
    wait("C", "STOPPED phase=idle")
    watch()
    latest(8, "STALE")
    # Each session needs a new subscription and a fresh read of the same aged ID.
    for _ in range(8):
        send("P", "DROP")
        latest(8, "STALE")
    send("P", "PAUSE")
    wait("C", r"RETRY .* stage=scan ")
    send("C", "STOP")
    wait("C", "STOPPED phase=idle")
    start()
    watch()
    latest(8, "STALE")
    send("P", "SAMPLE 2")
    latest(9, how="notify")
    latest(10, how="notify")
    wait("P", "AIR done count=2 offered=2 error=0")
    shutdown(send, wait)


def restart_trial(send, wait, name, reset):
    # Both boards must be idle. The publisher can have a retained reading.
    send("P", "HELLO")
    wait("P", r"AIR stats .* active=0 connected=0 .* busy=0 ")
    send("C", "HELLO")
    wait("C", r"CENTRAL phase=idle ")
    send("C", "WATCH " + name)
    wait("C", "SCAN ")
    send("C", "STOP")
    wait("C", "STOPPED phase=idle ")
    send("P", "START " + name)
    wait("P", "AIR start name=" + name + " status=0")
    send("C", "WATCH " + name)
    wait("C", r"AIR .* transport=read ")
    send("P", "SAMPLE 4")
    wait("C", r"AIR .* transport=notify state=LIVE ", 16)
    reset()
    wait("C", r"AIR .* transport=link state=OFFLINE ")
    send("P", "HELLO")
    wait("P", r"AIR stats .* seq=0 ")
    send("P", "START " + name)
    wait("C", r"AIR .* transport=read state=WAITING .* seq=0 ", 20)
    send("P", "SAMPLE 2")
    for seq in (1, 2):
        wait("C", rf"AIR .* transport=notify state=LIVE .* seq={seq} ", 16)
    wait("P", "AIR done count=2 offered=2 error=0")
    shutdown(send, wait)


def pair():
    import fcntl
    import serial

    request = json.loads(sys.stdin.buffer.readline())
    with ExitStack() as stack:
        ports = {}
        for key in ("P", "C"):
            tag = request[key]
            if not re.fullmatch("[0-9a-f]{16}", tag):
                raise ValueError("Invalid USB selector")
            lock = stack.enter_context((Path.home() / "esp-bench" / (tag + ".lock")).open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # locate is supplied by the bench tool on the USB host.
            ports[key] = stack.enter_context(serial.Serial(str(locate(tag)), 115200, timeout=1,
                                                           write_timeout=2, exclusive=True))
        time.sleep(0.25)
        for port in ports.values():
            port.reset_input_buffer()
        begin = time.monotonic_ns()

        def emit(key, message):
            print((time.monotonic_ns() - begin) // 1_000_000, key, message, flush=True)

        def send(key, command):
            emit(">" + key, command)
            ports[key].write(("\n" + command + "\n").encode("ascii"))

        def wait(key, pattern, seconds=9):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                readable, _, _ = select.select(list(ports.values()), [], [], 0.25)
                for port in readable:
                    role = "P" if port is ports["P"] else "C"
                    raw = port.read_until(size=600)
                    if not raw.endswith(b"\n"):
                        raise ValueError("Truncated USB line")
                    line = raw.decode("ascii").strip()
                    if not line:
                        continue
                    emit(role, line)
                    if role == key and re.match(pattern, line):
                        return line
            raise TimeoutError(f"Missing {key} {pattern}")

        def reset():
            from contextlib import redirect_stdout
            from io import StringIO
            emit(">P", "RESET")
            ports["P"].close()
            # The bench capacity probe resets only this selected C6. Never flash here.
            with redirect_stdout(StringIO()):
                run_tool({"id": request["P"], "profile": "c6"}, "flash-id")
            time.sleep(1)
            ports["P"] = stack.enter_context(serial.Serial(str(locate(request["P"])), 115200,
                                                           timeout=1, write_timeout=2, exclusive=True))
            time.sleep(0.25)
            ports["P"].reset_input_buffer()

        if request["restart"]:
            restart_trial(send, wait, request["name"], reset)
        else:
            exercise(send, wait, request["name"])
        emit("END", "PASS")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--sensor", required=True)
    parser.add_argument("--sense", required=True)
    parser.add_argument("--restart", action="store_true", help="reset the selected C6 mid-batch")
    args = parser.parse_args()
    if args.sensor == args.sense:
        parser.error("Select two distinct boards")
    runner = Path(__file__).resolve().parents[1] / "Bench/bench.py"
    code = runner.read_bytes() + b"\n" + Path(__file__).read_bytes()
    request = dict(P=args.sensor, C=args.sense, name=secrets.token_hex(4), restart=args.restart)
    command = ("~/esp-bench/.venv/bin/python -u -c 'import sys; "
               f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"air_pair\"}})'")
    subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=6", args.host, command],
                   input=code + json.dumps(request).encode() + b"\n", timeout=210, check=True)


if __name__ == "air_pair":
    pair()
elif __name__ == "__main__":
    run()
