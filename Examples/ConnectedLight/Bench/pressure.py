"""Measure competing traffic during a BLE hold. Run on the isolated Pi."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
from time import monotonic_ns, sleep

from experiment import command, peer, read, require, show, state, status, timing, usb


def pressure(server, host):
    with peer.accept(server) as web:
        status(web, "web")
        boot = state(host, "START", "web")["peer"]
        usb("S3 HOLD " + boot)
        until = monotonic_ns() + 10_000_000_000
        while monotonic_ns() < until:
            seen = read(host)
            show("POLL", seen)
            if seen["owner"] == "ble" and seen["on"]:
                break
            sleep(.05)
        else:
            raise TimeoutError("no BLE claim")

        # Never delay a command to finish an HTTP read. Keep at most one
        # request outstanding. Drop missed poll slots instead of catching up.
        start = monotonic_ns()
        next_read = start
        count = 0
        pending = None
        with ThreadPoolExecutor(max_workers=1) as reader:
            while monotonic_ns() - start < 24_000_000_000:
                if pending and pending.done():
                    show("SAMPLE", pending.result())
                    pending = None
                before = monotonic_ns()
                if pending is None and before >= next_read:
                    pending = reader.submit(read, host)
                    next_read = before + 250_000_000
                web.send("SET 1 0")
                web.expect("STALE")
                end = monotonic_ns()
                count += 1
                print("REFUSED", count, (before - start) // 1000, (end - before) // 1000, flush=True)
                # One in flight. Try at most 20 times a second.
                sleep(max(0, (before + 50_000_000 - monotonic_ns()) / 1e9))
            if pending:
                show("SAMPLE", pending.result())
        print("DURATION_US", (monotonic_ns() - start) // 1000, flush=True)
        while monotonic_ns() - start < 42_000_000_000:
            snapshot = read(host)
            show("DRAIN", snapshot)
            if snapshot["owner"] == "idle":
                break
            command(web, "SET 1 0", "STALE")
            sleep(.25)
        else:
            raise TimeoutError("no BLE release")
        usb("S3 WAIT")
        result = timing(host, "WINDOW")
        require(result["ble_writes"] == 301 and result["edges"] == 2 and
                result["expired_on"] == result["expired_zero"] == 0 and
                2 <= result["gap_at"] <= 301 and result["lit_tick_us"] > 0, result)
        command(web, "SET 1 0", "STALE")
        web.close()
    with peer.accept(server) as next_web:
        status(next_web, "web")
        command(next_web, "SET 1 0", "APPLIED")
        require(state(host, "RETURN", "web", 0)["peer"] == boot, "unexpected restart")
        next_web.close()


if __name__ == "__main__":
    args = ArgumentParser(description=__doc__)
    args.add_argument("host", type=IPv4Address)
    args.add_argument("--bind", required=True, type=IPv4Address)
    options = args.parse_args()
    with peer.listen(str(options.bind)) as listener:
        usb("C6 SOURCE")
        pressure(listener, str(options.host))
        usb("C6 PAUSE")
        print("PASS pressure")
