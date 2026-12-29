"""Pi half of the connected light experiments. The USB relay drives both XIAOs."""
from argparse import ArgumentParser
from contextlib import closing
from http.client import HTTPConnection
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trial import command, peer, read, require, show


def usb(action, wait=True):
    print("USB", action, flush=True)
    if wait:
        require(input() == "OK", action)


def state(host, label, owner, value=None):
    s = read(host)
    show(label, s)
    require(s["owner"] == owner and s["current"] == int(value is not None)
            and s["percent"] == (value or 0), s)
    return s


def wait_idle(host, label, timeout=4):
    until = monotonic() + timeout
    while monotonic() < until:
        s = read(host)
        show(label, s)
        if s["owner"] == "idle":
            require(not s["current"] and not s["on"], s)
            return s
        sleep(.04)
    raise TimeoutError(label)


def timing(host, label):
    with closing(HTTPConnection(host, timeout=4)) as client:
        client.request("GET", "/timing")
        with client.getresponse() as response:
            require(response.status == 200, label)
            result = json.loads(response.read())
    show(label, result)
    return result


def status(client, expected, value=None):
    client.send("STATUS")
    text = client.text()
    print("WS", text, flush=True)
    label, owner, session, current, percent, on = text.split()
    require(label == "STATUS" and owner == expected and
            (int(session) == 0) == (expected == "idle") and
            int(current) == int(value is not None) and
            int(percent) == (value or 0) and int(on) == int(bool(value)), text)
    return int(session)


def delayed(client, line, delay, expected):
    start, value = line.rsplit(" ", 1)
    client.frame(1, (start + " ").encode(), final=False)
    client.frame(9, b"seen")
    require(client.receive() == (10, b"seen"), "no fragment acknowledgement")
    sleep(delay)
    client.frame(0, value.encode())
    client.expect(expected)
    print("DELAYED", line, int(delay * 1000), expected, flush=True)


def cut(server, host):
    """Force a web-owned outage, a live BLE close and a local host reset."""
    with peer.accept(server) as web:
        first = status(web, "web")
        start = state(host, "START", "web")
        name = start["peer"]
        require(first == start["session"], start)
        command(web, "SET 1 0", "APPLIED")
        sleep(.35)
        t = timing(host, "ZERO")
        require(t["edges"] == 0 and t["expired_zero"] == 1, t)
        delayed(web, "SET 2 85", .32, "EXPIRED")
        command(web, "SET 2 85", "APPLIED")
        # A second round trip can outlast the command. Verify the lit cutoff on the C6.
        usb("C6 DROP")
        with peer.accept(server) as replacement:
            require(status(replacement, "web") > first, "expected a new WebSocket")
            require(state(host, "WIFI_BACK", "web")["peer"] == name, "boot changed")
            t = timing(host, "AFTER_DROP")
            require(t["edges"] == 2 and t["web_cutoffs"] == 1 and not t["expired_on"], t)
            usb("S3 CUT " + name)
            idle = wait_idle(host, "CUT")
            require(idle["cutoffs"] == 1 and idle["drops"] == 1, idle)
            command(replacement, "SET 1 70", "STALE")
            replacement.close()

    with peer.accept(server) as fresh:
        status(fresh, "web")
        usb("S3 LINK " + name)
        status(fresh, "ble")
        state(host, "ATTACHED", "ble")
        usb("S3 WRITE 77 73 0")
        usb("S3 GONE")
        idle = wait_idle(host, "RESET")
        require(idle["cutoffs"] == 2 and idle["drops"] == 2 and idle["peer"] == name, idle)
        command(fresh, "SET 1 70", "STALE")
        usb("S3 LINK " + name)
        status(fresh, "ble")
        usb("S3 WRITE 1 50 0")
        usb("S3 READ 50")
        usb("S3 LEAVE")
        idle = wait_idle(host, "RELINKED")
        require(idle["cutoffs"] == 3 and idle["drops"] == 3, idle)
        fresh.close()
    with peer.accept(server) as recovered:
        status(recovered, "web")
        command(recovered, "SET 1 40", "APPLIED")
        state(host, "RECOVERED", "web", 40)
        sleep(.36)
        state(host, "EXPIRED", "web")
        t = timing(host, "TIMING")
        require(t["expired_on"] == t["expired_zero"] == t["web_cutoffs"] == 1 and
                t["edges"] == 10 and t["ble_writes"] == 3, t)
        recovered.close()


def session(client):
    client.send("SESSION")
    text = client.text()
    print("WS", text, flush=True)
    label, value = text.split()
    require(label == "SESSION" and int(value) > 0, text)
    return int(value)


def sign(server, host):
    """The first successful writer holds the sign, even when it writes zero."""
    with peer.accept(server) as web:
        first = session(web)
        status(web, "idle")
        name = state(host, "START", "idle")["peer"]
        usb("S3 LINK " + name)
        status(web, "idle")
        command(web, f"SET {first} 1 -1", "RANGE")
        command(web, f"SET {first} 1 0", "APPLIED")
        s = state(host, "ZERO", "web", 0)
        usb("S3 WRITE 1 60 131")
        status(web, "web", 0)
        command(web, f"SET {first} 2 40", "APPLIED")
        usb("S3 READ 40")
        state(host, "RENEWED", "web", 40)
        command(web, f"SET {first} 2 90", "ORDER")
        sleep(.55)
        require(wait_idle(host, "FREE")["expiries"] == s["expiries"] + 1, "renew or duplicate")
        usb("S3 WRITE 1 60 0")
        # Snapshot promptly. A BUSY reply may arrive after this claim has lapsed.
        b = state(host, "TAKEN", "ble", 60)
        status(web, "ble", 60)
        command(web, f"SET {first} 3 30", "BUSY")
        usb("S3 WRITE 1 60 128")
        sleep(.55)
        command(web, f"SET {first} 3 30", "APPLIED")
        again = state(host, "RECLAIMED", "web", 30)
        require(again["session"] == s["session"] and again["expiries"] == b["expiries"] + 1, again)
        usb("S3 LEAVE")
        after = state(host, "OTHER_LEFT", "web", 30)
        require(after["drops"] == b["drops"] + 1 and not after["cutoffs"], after)
        delayed(web, f"SET {first} 4 80", .54, "EXPIRED")
        status(web, "idle")
        command(web, f"SET {first} 4 50", "APPLIED")
        web.close()
    with peer.accept(server) as second:
        current = session(second)
        require(current > first, "same session")
        status(second, "idle")
        command(second, f"SET {first} 5 100", "STALE")
        usb("S3 LINK " + name)
        usb("S3 WRITE 1 70 0")
        command(second, f"SET {current} 1 60", "BUSY")
        usb("S3 LEAVE")
        idle = wait_idle(host, "HOLDER_LEFT")
        require(idle["cutoffs"] == 1 and idle["drops"] == 2, idle)
        command(second, f"SET {current} 1 60", "APPLIED")
        last = state(host, "FINAL", "web", 60)
        require(last["session"] > s["session"] and last["peer"] == name, last)
        second.close()
    wait_idle(host, "CLOSED")


def sustain(server, host):
    """Sign, one long-lived WebSocket. Watch all competing attempts."""
    with peer.accept(server) as web:
        current = session(web)
        name = state(host, "START", "idle")["peer"]
        start = monotonic()
        for seq in range(1, 31):
            sleep(max(0, start + (seq - 1) * .10 - monotonic()))
            command(web, f"SET {current} {seq} 80", "APPLIED")
        print("RENEWAL_MS", int((monotonic() - start) * 1000), flush=True)
        require(state(host, "RENEWED", "web", 80)["expiries"] == 0, "interrupted renewal")
        sleep(.6)
        free = state(host, "FREE", "idle")
        require(free["expiries"] == 1 and free["last_ms"] >= 500, free)
        usb("S3 HOLD " + name)
        limit = monotonic() + 10
        while monotonic() < limit:
            local = read(host)
            show("POLL", local)
            if local["owner"] == "ble" and local["percent"] == 60:
                break
            sleep(.05)
        else:
            raise TimeoutError("no BLE hold")
        limit = monotonic() + 40
        blocked = 0
        while monotonic() < limit:
            s = read(host)
            show("HOLD", s)
            require(s["peer"] == name and s["expiries"] == 1, s)
            if s["owner"] == "idle":
                break
            require(s["owner"] == "ble" and s["session"] == local["session"] and s["current"], s)
            # Stop challenging before the final zero and voluntary disconnect.
            if monotonic() - start < 31:
                command(web, f"SET {current} 31 0", "BUSY")
                blocked += 1
            else:
                require(session(web) == current, "lost waiting session")
            sleep(.18)
        else:
            raise TimeoutError("no BLE release")
        usb("S3 WAIT")
        require(blocked >= 50, blocked)
        require(session(web) == current, "lost waiting session")
        command(web, f"SET {current} 31 0", "APPLIED")
        require(state(host, "RECLAIMED", "web", 0)["session"] == current, "new socket")
        sleep(.6)
        usb("S3 LINK " + name)
        usb("S3 WRITE 1 60 0")
        state(host, "BEFORE_CLOSE", "ble", 60)
        web.close()
        state(host, "AFTER_CLOSE", "ble", 60)
        idle = wait_idle(host, "AWAIT_EXPIRY")
        require(idle["expiries"] == 3 and idle["drops"] == 1 and idle["last_ms"] >= 500, idle)
        usb("S3 READ 0")
        usb("S3 LEAVE")
    with peer.accept(server) as fresh:
        new = session(fresh)
        require(new > current, "old session")
        require(state(host, "RELEASE", "idle")["drops"] == 2, "missing disconnect")
        command(fresh, f"SET {new} 1 50", "APPLIED")
        state(host, "NEW", "web", 50)
        fresh.close()


def hold(server, host):
    with peer.accept(server) as web:
        status(web, "web")
        name = state(host, "START", "web")["peer"]
        usb("S3 HOLD " + name)
        until = monotonic() + 10
        while monotonic() < until:
            s = read(host)
            show("POLL", s)
            if s["owner"] == "ble" and s["percent"] == 60:
                break
            sleep(.08)
        else:
            raise TimeoutError("no BLE hold")
        command(web, "SET 1 0", "STALE")
        usb("C6 DROP")
        with peer.accept(server) as other:
            require(status(other, "ble", 60) == s["session"], "holder changed")
            deadline = monotonic() + 40
            while monotonic() < deadline:
                observation = read(host)
                show("HOLD", observation)
                require(observation["peer"] == name and observation["expiries"] == s["expiries"], observation)
                if observation["owner"] == "idle":
                    break
                require(observation["owner"] == "ble" and observation["session"] == s["session"] and
                        observation["current"] and observation["percent"] in (0, 60), observation)
                command(other, "SET 1 0", "STALE")
                sleep(.20)
            else:
                raise TimeoutError("no BLE release")
            usb("S3 WAIT")
            command(other, "SET 1 0", "STALE")
            other.close()
    with peer.accept(server) as fresh:
        status(fresh, "web")
        t = timing(host, "TIMING")
        require(t["ble_writes"] == 301 and t["edges"] == 2 and t["expired_on"] == 0, t)
        command(fresh, "SET 1 0", "APPLIED")
        fresh.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("trial", choices=("cut", "hold", "sign", "sustain"))
    parser.add_argument("host", type=IPv4Address)
    parser.add_argument("--bind", required=True, type=IPv4Address)
    args = parser.parse_args()
    with peer.listen(str(args.bind)) as listener:
        usb("C6 SOURCE")
        {"cut": cut, "hold": hold, "sign": sign, "sustain": sustain}[args.trial](listener, str(args.host))
        usb("C6 PAUSE")
        print("PASS", args.trial)
