#!/usr/bin/env python3
"""Run both production UDP roles on localhost with file-backed checkpoints."""

import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def build(root):
    # Reserve two adjacent ephemeral ports while compiling the matching pair.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ap, \
         socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as station:
        ap.bind(("127.0.0.1", 0))
        port = ap.getsockname()[1]
        if port == 65535:
            return False
        try:
            station.bind(("127.0.0.1", port + 1))
        except OSError:
            return False
        for role in ("ap", "station"):
            flags = ["-DCONFIG_HALOW_AP_MODE=1"] if role == "ap" else []
            if os.environ.get("SANITIZE") == "1":
                flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-sanitize-recover=all"]
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++26", "-O2", "-DNDEBUG", "-pthread",
                            "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti", *flags,
                            f"-DTELEMETRY_PORT={port}", "-Iinclude", "-I..", "board.cpp",
                            "../delivery.cpp", "../exchange.cpp", "-o", root / role],
                           cwd=HERE, check=True, timeout=60)
        return True


def exercise(root):
    children = {}
    logs = {"ap": [], "station": []}
    deadline = time.monotonic() + 20

    def wait(role, marker):
        log = logs[role][-1]
        while time.monotonic() < deadline:
            require(children[role].poll() is None, f"{role} exited before reset")
            if marker in log.read_text().splitlines():
                return
            time.sleep(0.01)
        raise RuntimeError(f"Timeout waiting for {role} {marker}")

    def boot(role, command, mode, state):
        log = root / f"{role}-{len(logs[role])}.txt"
        logs[role].append(log)
        with log.open("w") as output:
            children[role] = subprocess.Popen([root / role, command, mode], cwd=root,
                                               stdout=output, stderr=subprocess.STDOUT)
        wait(role, f"LINK state run=12345 {state}")
        wait(role, "WIFI ip=127.0.0.1")

    def reset(role):
        child = children.pop(role)
        child.kill()
        require(child.wait(timeout=2) < 0, f"{role} was not running at reset")

    try:
        boot("ap", "seed", "faults", "last=0 sum=0")
        boot("station", "seed", "faults", "first=1 used=8")
        wait("station", "LINK pressure blocked=1024 capacity=8")
        wait("ap", "LINK drop id=2")
        wait("ap", "LINK hold id=4")
        reset("ap")
        boot("ap", "open", "faults", "last=4 sum=42")

        wait("station", "LINK hold id=6")
        reset("station")
        boot("station", "open", "clean", "first=6 used=8")

        wait("ap", "LINK hold id=8")
        reset("station")
        reset("ap")
        boot("ap", "open", "clean", "last=8 sum=196")
        boot("station", "open", "clean", "first=8 used=8")
        wait("station", "LINK drained next=17")
        reset("station")
        reset("ap")

        ap, station = ("".join(log.read_text() for log in logs[role]) for role in ("ap", "station"))
        ids = range(1, 17)
        require(re.findall(r"^LINK apply .+$", ap, re.M) ==
                [f"LINK apply id={i} sum={7 * i * (i - 1) // 2}" for i in ids], "Wrong applications")
        require(re.findall(r"^LINK duplicate id=(\d+) ", ap, re.M) == ["2", "4", "6", "8"],
                "Missing or unexpected retry")
        require(re.findall(r"^LINK confirmed .+$", station, re.M) ==
                [f"LINK confirmed id={i} used={min(8, 16 - i)}" for i in ids], "Wrong confirmations")

        for role, expected in [("ap", "last=16 sum=840"), ("station", "first=17 used=0")]:
            checkpoint = subprocess.check_output([root / role, "open", "inspect"], cwd=root,
                                                 timeout=2, text=True)
            require(checkpoint == f"LINK state run=12345 {expected}\n", f"Bad {role} checkpoint")
            print(role, checkpoint.strip())
    except Exception:
        for role, files in logs.items():
            for log in files:
                print(log.name, log.read_text(), sep="\n")
        raise
    finally:
        for child in children.values():
            child.kill()
            child.wait(timeout=2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(scratch)
        require(any(build(directory) for _ in range(10)), "No adjacent loopback UDP ports")
        exercise(directory)
    print("Delivery loopback passed ACK loss, receiver, sender and joint restarts.")
