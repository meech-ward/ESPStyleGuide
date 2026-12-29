"""Run the Ethernet probes inside two prepared, isolated Linux network namespaces."""

import argparse
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_udp(receiver, sender, count=20):
    rows = sender.splitlines()
    require(len(rows) == count + 2 and sender.endswith("\n"), "Incomplete or extra UDP sender records")
    start = re.fullmatch(rf"UDP START run=([0-9]+) count={count} timeout_ms=750 gap_ms=100", rows[0])
    require(start and int(start[1]) < 2**32, "Bad UDP start")
    run = start[1]
    echoes = ["UDP READY\n"]
    for seq, line in enumerate(rows[1:-1], 1):
        reply = re.fullmatch(rf"UDP REPLY run={run} seq={seq} state=ok elapsed_us=([0-9]+) ignored=0 error=0", line)
        require(reply and int(reply[1]) < 750_000, f"Invalid UDP reply {seq}")
        echoes.append(f"UDP ECHO run={run} seq={seq}\n")
    require(rows[-1] == f"UDP END run={run} sent={count} matched={count} lost=0 ignored=0 errors=0 error=0",
            "Bad UDP totals")
    require(receiver == "".join(echoes), "Receiver must echo the same run and sequences in order")


def check_tcp(receiver, sender, size=262144):
    runs = []
    for role, output in (("ap", receiver), ("station", sender)):
        end = re.fullmatch(rf"TCP END role={role} run=([0-9]+) bytes={size} expected={size} "
                           r"elapsed_us=([0-9]+) error=0\n", output)
        require(end and int(end[1]) < 2**32 and int(end[2]) < 30_000_000, f"Bad TCP result on {role}")
        runs.append(end[1])
    require(runs[0] == runs[1], "TCP run identifiers differ")


def wait_for(server, ready, reason):
    deadline = time.monotonic() + 3
    while server.poll() is None and time.monotonic() < deadline:
        if ready():
            return
        time.sleep(.025)
    raise ValueError(reason)


def exchange(ap, station, binary, protocol, extended=False):
    def listening():
        # TCP accepts exactly one connection. A readiness connection would consume it.
        result = subprocess.run(ap + ["ss", "-Hltn", "sport = :42223"], check=True,
                                text=True, stdout=subprocess.PIPE, timeout=2)
        return "192.0.2.1:42223" in result.stdout.split()

    udp = protocol == "udp"
    profile = "ethernet-long" if extended else "ethernet"
    count = 60 if extended else 20
    # The client deadline includes each 750 ms receive and each 100 ms gap.
    budget = count * .85 + 5 if udp else 33
    with tempfile.TemporaryFile() as trace:
        def output():
            # Reading with pread leaves the listener's write offset alone.
            return os.pread(trace.fileno(), 8192, 0).decode("ascii")

        listener = ap + [binary, protocol, "listen", profile]
        server = subprocess.Popen(listener, stdout=trace)
        try:
            ready = (lambda: output().startswith("UDP READY\n")) if udp else listening
            wait_for(server, ready, f"{protocol} listener failed to start")
            client = subprocess.run(station + [binary, protocol, "send", profile],
                                    text=True, stdout=subprocess.PIPE, timeout=budget)
            print(client.stdout, end="", flush=True)
            require(client.returncode == 0, f"{protocol} sender failed")
            if udp:
                # serve() prints each row after sendto and stays open for other clients.
                wait_for(server, lambda: output().count("\n") >= count + 1, "Missing UDP echoes")
                server.terminate()
                require(server.wait(timeout=2) == -signal.SIGTERM, "UDP listener stopped unexpectedly")
            else:
                require(server.wait(timeout=3) == 0, "TCP receiver failed")
        finally:
            if server.poll() is None:
                server.kill()
            server.wait()
            receiver = output()
            print(receiver, end="", flush=True)
        if udp:
            check_udp(receiver, client.stdout, count)
        else:
            check_tcp(receiver, client.stdout, 4194304 if extended else 262144)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap", type=int, help="PID in the 192.0.2.1 namespace")
    parser.add_argument("station", type=int, help="PID in the 192.0.2.2 namespace")
    parser.add_argument("--binary", type=Path, default=Path(__file__).parent / ".build/bridge")
    parser.add_argument("--protocol", choices=("udp", "tcp", "both"), default="both")
    parser.add_argument("--long", action="store_true", help="60 UDP requests or a 4 MiB TCP transfer")
    args = parser.parse_args()
    try:
        require(args.ap > 0 and args.station > 0, "Expected positive PIDs")
        require(not Path(f"/proc/{args.ap}/ns/net").samefile(f"/proc/{args.station}/ns/net"),
                "Both PIDs share the same network namespace")
        ap = ["nsenter", "-t", str(args.ap), "--net"]
        station = ["nsenter", "-t", str(args.station), "--net"]
        for protocol in (("udp", "tcp") if args.protocol == "both" else (args.protocol,)):
            exchange(ap, station, str(args.binary.resolve()), protocol, args.long)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Bridge trial failed: {exc}\n")


if __name__ == "__main__":
    main()
