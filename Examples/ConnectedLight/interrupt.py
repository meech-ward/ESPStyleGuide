"""On the Pi, keep reading state during independent Wi-Fi and BLE failures."""
import argparse
from ipaddress import IPv4Address
from time import monotonic, sleep

from trial import command, peer, read, require, show


def wait(host, predicate, timeout):
    end = monotonic() + timeout
    while monotonic() < end:
        state = read(host)
        if predicate(state):
            return state
        sleep(.15)
    raise TimeoutError(state)


def run(server, host):
    with peer.accept(server, timeout=75) as web:
        command(web, "READY", "FORMAT")
        start = read(host)
        show("START", start)
        require(start["owner"] == "web", start)
        command(web, "SET 1 0", "APPLIED")
        print("HOLD", start["peer"], flush=True)
        local = wait(host, lambda s: s["owner"] == "ble" and s["on"], 12)
        show("LOCAL", local)
        command(web, "SET 2 0", "STALE")
        print("DROP WIFI NOW", flush=True)
        # Wait for a new session, even if TCP has yet to discover the old loss.
        with peer.accept(server, timeout=22) as other:
            command(other, "SET 1 0", "STALE")
            recovered = read(host)
            show("WIFI_BACK", recovered)
            require(recovered["owner"] == "ble" and recovered["percent"] == 60 and
                    recovered["session"] == local["session"], recovered)
            other.close()
    with peer.accept(server) as displaced:
        deadline = monotonic() + 39
        n = 0
        while monotonic() < deadline:
            state = read(host)
            if state["owner"] == "idle":
                break
            require(state["owner"] == "ble", state)
            displaced.send("SET 1 0")
            displaced.expect("STALE")
            n += 1
            sleep(.4)
        else:
            raise TimeoutError("Expected the hold to end")
        require(state["drops"] == start["drops"] + 1 and not state["current"], state)
        show("RELEASE", state)
        print("REFUSED", n)
        command(displaced, "SET 1 80", "STALE")
        displaced.close()
    with peer.accept(server) as fresh:
        command(fresh, "SET 1 0", "APPLIED")
        print("DROP BLE", start["peer"], flush=True)
        # The Sense resets immediately after confirming the nonzero write.
        held = wait(host, lambda s: s["owner"] == "ble" and s["on"], 12)
        show("ABRUPT", held)
        before = monotonic()
        off = wait(host, lambda s: not s["on"], 4)
        print(f"OBSERVED_OFF elapsed_ms={int((monotonic()-before)*1000)}")
        show("OFF", off)
        require(off["expiries"] == held["expiries"] + 1 or off["cutoffs"] == held["cutoffs"] + 1, off)
        gone = wait(host, lambda s: s["owner"] == "idle", 8)
        require(gone["drops"] == start["drops"] + 2, gone)
        show("GONE", gone)
        command(fresh, "SET 2 90", "STALE")
        fresh.close()
    with peer.accept(server) as final:
        command(final, "SET 1 0", "APPLIED")
        final.close()
    print("PASS Wi-Fi and BLE failures, fresh control")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("host", type=IPv4Address)
    args.add_argument("--bind", required=True, type=IPv4Address)
    options = args.parse_args()
    with peer.listen(str(options.bind)) as listener:
        print("READY", flush=True)
        run(listener, str(options.host))
