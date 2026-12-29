"""Exercise the actual two host roles over loopback, with separate process deadlines."""

import errno
import re
import select
import socket
import subprocess
import sys
import time


def require(ok, details):
    if not ok:
        raise SystemExit(f"Bridge check failed: {details}")


def command(protocol, role, port):
    return [sys.argv[1], protocol, role, "loopback", str(port)]


def run(protocol, port):
    return subprocess.run(command(protocol, "send", port), text=True, stdout=subprocess.PIPE, timeout=4)


def port_for(kind):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def exchange(protocol, port):
    server = subprocess.Popen(command(protocol, "listen", port), stdout=subprocess.PIPE, text=True)
    try:
        if protocol == "udp":
            require(select.select([server.stdout], [], [], 2)[0], "UDP listener startup")
            require(server.stdout.readline() == "UDP READY\n", "UDP bind")
        client = run(protocol, port)
        # stream::receive has no ready event. A startup race can refuse connect.
        for _ in range(10):
            if protocol != "tcp" or not client.stdout.endswith(f"elapsed_us=0 error={errno.ECONNREFUSED}\n"):
                break
            time.sleep(.02)
            client = run(protocol, port)
        require(client.returncode == 0, client.stdout)
        output, _ = server.communicate(timeout=4)
        require(server.returncode == 0, output)
        return output, client.stdout
    finally:
        if server.poll() is None:
            server.kill()
        server.wait()


receiver, sender = exchange("udp", port_for(socket.SOCK_DGRAM))
start = re.match(r"UDP START run=(\d+) count=5 timeout_ms=150 gap_ms=20\n", sender)
require(start, sender)
run_id = start[1]
require(receiver.splitlines() == [f"UDP ECHO run={run_id} seq={i}" for i in range(1, 6)] +
        ["UDP STOP error=0"], receiver)
require(re.findall(rf"UDP REPLY run={run_id} seq=(\d+) state=ok ", sender) == list("12345"), sender)
require(sender.endswith(f"UDP END run={run_id} sent=5 matched=5 lost=0 ignored=0 errors=0 error=0\n"), sender)

receiver, sender = exchange("tcp", port_for(socket.SOCK_STREAM))
record = r"TCP END role={} run=(\d+) bytes=262144 expected=262144 elapsed_us=\d+ error=0\n"
left = re.fullmatch(record.format("ap"), receiver)
right = re.fullmatch(record.format("station"), sender)
require(left and right and left[1] == right[1], (receiver, sender))

# Keep the destination bound, but never echo a packet or accept a connection.
for kind, protocol in [(socket.SOCK_DGRAM, "udp"), (socket.SOCK_STREAM, "tcp")]:
    with socket.socket(socket.AF_INET, kind) as sink:
        sink.bind(("127.0.0.1", 0))
        result = run(protocol, sink.getsockname()[1])
        require(result.returncode == 1, result)
        if protocol == "udp":
            require("sent=5 matched=0 lost=5" in result.stdout, result.stdout)
        else:
            require("bytes=0 " in result.stdout and " error=0\n" not in result.stdout, result.stdout)

for value in ["0", "65536", "1234abc"]:
    result = subprocess.run(command("udp", "listen", value), stderr=subprocess.PIPE, timeout=2)
    require(result.returncode == 2, result)
print("Bridge host loopback passed 5 UDP echoes, 256 KiB TCP, silent peers and invalid ports.")
