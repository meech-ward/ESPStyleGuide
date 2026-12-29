"""Pi peer for a C6 light and an S3 running Control/Ble's central profile."""
import argparse
from contextlib import closing
from http.client import HTTPConnection
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "SocketClient"))
import peer
from peer import require


def read(host):
    with closing(HTTPConnection(host, timeout=4)) as client:
        client.request("GET", "/state")
        with client.getresponse() as response:
            require(response.status == 200, response.status)
            state = json.loads(response.read())
    require(state["on"] == int(state["percent"] != 0) and
            (state["current"] or not state["on"]), state)
    return state


def show(label, state):
    print(label, json.dumps(state, separators=(",", ":")), flush=True)


def command(client, text, expected):
    client.send(text)
    client.expect(expected)
    print("COMMAND", text, expected, flush=True)


def run(server, host):
    with peer.accept(server, timeout=75) as ws:
        # A successful upgrade on the Pi can precede the C6 connected callback.
        # Round-trip an invalid command before observing state on a second socket.
        command(ws, "READY", "FORMAT")
        initial = read(host)
        require(initial["owner"] == "web" and not initial["current"], initial)
        show("START", initial)
        command(ws, "SET 1 101", "RANGE")
        command(ws, "SET broken", "FORMAT")
        # The first fragment counts towards the local lifetime.
        ws.frame(1, b"SET 1 ", final=False)
        ws.frame(9, b"seen")
        require(ws.receive() == (10, b"seen"), "Missing fragment barrier")
        sleep(.32)
        ws.frame(0, b"80")
        ws.expect("EXPIRED")
        print("DELAYED EXPIRED", flush=True)
        command(ws, "SET 1 80", "APPLIED")
        on = read(host)
        show("AFTER_SET", on)
        command(ws, "SET 1 0", "ORDER")
        sleep(.35)
        off = read(host)
        show("AFTER_TIMEOUT", off)
        require(not off["current"] and off["expiries"] == initial["expiries"] + 1 and
                off["last_ms"] >= 250, off)
        command(ws, "SET 2 0", "APPLIED")
        show("AFTER_ZERO", read(host))

        print("HOLD", initial["peer"], flush=True)
        deadline = monotonic() + 65
        samples = stale = 0
        seq = 3
        while monotonic() < deadline:
            state = read(host)
            if state["owner"] == "idle":
                require(samples > 1, "BLE disconnected before sampling")
                break
            if state["owner"] == "ble":
                samples += 1
                if samples == 1 or samples % 10 == 0:
                    show("LOCAL", state)
                ws.send(f"SET {seq} 0")
                ws.expect("STALE")
                stale += 1
            else:
                ws.send(f"SET {seq} 60")
                reply = ws.text()
                # The handoff may land between the HTTP read and the command.
                require(reply in ("APPLIED", "STALE"), reply)
            seq += 1
            sleep(.22)
        else:
            raise TimeoutError("Expected a BLE hold and disconnect")
        show("RELEASE", state)
        require(state["drops"] == initial["drops"] + 1 and not state["current"], state)
        command(ws, f"SET {seq} 90", "STALE")
        print(f"PREEMPTED polls={samples} refused={stale}", flush=True)
        ws.close()

    with peer.accept(server) as fresh:
        command(fresh, "READY", "FORMAT")
        state = read(host)
        show("REJOIN", state)
        require(state["owner"] == "web" and state["session"] != initial["session"] and
                not state["current"], state)
        command(fresh, "SET 1 70", "APPLIED")
        show("RESTORED", read(host))
        command(fresh, "SET 2 0", "APPLIED")
        fresh.close()
    print("PASS old writer rejected, new writer accepted", flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("host", type=IPv4Address)
    args.add_argument("--bind", required=True, type=IPv4Address)
    options = args.parse_args()
    with peer.listen(str(options.bind)) as listener:
        print("READY", flush=True)
        run(listener, str(options.host))
