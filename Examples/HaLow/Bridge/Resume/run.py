"""Launch both ends inside prepared network namespaces, or run a local check."""
import argparse
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys

from replay import check, require


BINARY = Path(__file__).resolve().parent / ".build/resume"


def exchange(left, right, case, network):
    transfer = str(secrets.randbelow(2**32 - 1) + 1)
    mode = "loss" if case == "loss" else "clean"
    port = "0" if network == "loopback" else "42226"
    listener = left + [BINARY, "listen", network, port, transfer, mode]
    with subprocess.Popen(listener, stdout=subprocess.PIPE, text=True) as server:
        try:
            require(select.select([server.stdout], [], [], 4)[0], "listener startup expired")
            ready = server.stdout.readline()
            m = re.fullmatch(rf"RX READY id={transfer} port=([0-9]+)\n", ready)
            require(m and (port == "0" or port == m[1]), "listener failed to bind")
            sender = right + [BINARY, "send", network, m[1], transfer, mode]
            client = subprocess.run(sender, stdout=subprocess.PIPE, text=True, timeout=78)
            if client.returncode:
                server.terminate()
            receiver, _ = server.communicate(timeout=5)
        finally:
            if server.poll() is None:
                server.kill()
    trace = f"RESUME case={case} network={network}\n" + ready + receiver + client.stdout
    print(trace, end="", flush=True)
    require(server.returncode == client.returncode == 0, "transfer did not finish on both ends")
    return check(trace, case)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listener", type=int)
    parser.add_argument("sender", type=int)
    parser.add_argument("case", choices=("clean", "loss", "outage"))
    args = parser.parse_args()

    def enter(pid):
        return ["nsenter", "-t", str(pid), "--net"]

    try:
        require(args.listener > 0 and args.sender > 0, "Invalid PIDs")
        nets = [Path(f"/proc/{pid}/ns/net") for pid in (args.listener, args.sender)]
        require(not nets[0].samefile(nets[1]) and all(not n.samefile("/proc/self/ns/net") for n in nets),
                "Use two separate endpoint namespaces")
        summary = exchange(enter(args.listener), enter(args.sender), args.case, "ethernet")
        print(summary, file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Resume failed: {error}\n")


if __name__ == "__main__":
    main()
