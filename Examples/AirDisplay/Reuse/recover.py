"""Interrupt ONLY the already joined Room Monitor twice during 24 panel polls."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import re
from select import select
import sys
import time

sys.path.append(str(Path(__file__).resolve().parents[2] / "OfflineStorage/Endurance"))
from run import bench, serial_port


def healthy(line):
    bench.require(not line.startswith(("ESP-ROM:", "rst:", "Guru Meditation Error", "WIFI READY",
                  "DISPLAY halted", "ROOM boot=", "ROOM fault=", "ROOM invalid")), "Reset or device fault")


def source(panel, address):
    panel.write(f"\nSOURCE {address}\n".encode())
    confirmed = False
    clear_views = 0
    for line in bench.serial_lines(panel, time.monotonic() + 12):
        healthy(line)
        if line == "WIFI source=ok":
            if str(address) != "0.0.0.0":
                return
            confirmed = True
        elif confirmed and line.startswith("DISPLAY state=SET SOURCE ") and " poll=0 " in line:
            clear_views += 1
            if clear_views == 2:
                return  # Allow an old request and inter-poll wait to finish.
    raise SystemExit("Panel did not confirm source selection")


def capture(panel, monitor, address, boot, log):
    bench.require(address.is_private and not (address.is_loopback or address.is_unspecified or
                  address.is_reserved or address.is_link_local), "Use a private test network")
    bench.require(re.fullmatch("[a-f0-9]{16}", boot) and int(boot, 16), "Expected current sensor boot")
    panel.reset_input_buffer()
    source(panel, "0.0.0.0")
    monitor.reset_input_buffer()
    start = time.monotonic()
    print(f"START boot={boot}", file=log, flush=True)

    def record(text):
        print(f"{int(1000*(time.monotonic()-start))} {text}", file=log, flush=True)

    # Start with an independently observed conversion, so even the first
    # nonempty display view can be checked against this monitor's USB rows.
    for line in bench.serial_lines(monitor, start + 12):
        healthy(line)
        if line.startswith("ROOM seq=") and bench.ROOM_ROW.fullmatch(line):
            record(line)
            break
    else:
        raise SystemExit("No monitor conversions")

    source(panel, address)
    n = sent = leases = 0
    due = None
    eligible = False
    while time.monotonic() < start + 162:
        if due is not None and time.monotonic() >= due:
            bench.require(time.monotonic() - due < .15 and leases == sent, "Missed DROP window")
            monitor.write(b"\nDROP\n")
            record(f"DROP after={n}")
            sent += 1
            due = None
        wait = .25 if due is None else max(0, due - time.monotonic())
        for port in select([monitor, panel], [], [], wait)[0]:
            raw = port.read_until(size=2048)
            bench.require(raw.endswith(b"\n"), "Interrupted USB line")
            line = raw.rstrip(b"\r\n").decode("ascii", "replace")
            healthy(line)
            if port is monitor:
                if line.startswith("ROOM seq="):
                    bench.require(bench.ROOM_ROW.fullmatch(line), "Bad monitor sample")
                elif line.startswith("WIFI ip="):
                    bench.require(line == f"WIFI ip={address}" and leases < sent, "Unexpected monitor lease")
                    leases += 1
                    line = "WIFI lease"
                elif line.startswith("WIFI "):
                    bench.require(line == "WIFI drop=ESP_OK" or
                                  re.fullmatch(r"WIFI disconnected reason=8 rssi=-?\d+", line),
                                  "Unexpected monitor Wi-Fi event")
                else:
                    continue
            elif line.startswith("FETCH "):
                n += 1
                bench.require(due is None and line.startswith(f"FETCH n={n} "), "Unexpected poll or reset")
                fetched = time.monotonic()
                eligible = (2 <= n <= 5 and not sent and "mode=fresh " in line or
                            14 <= n <= 17 and sent == 1 and "mode=reuse " in line and
                            "carried=1 connects=0 " in line and line.endswith("kept=1"))
            elif line.startswith("DISPLAY state="):
                if " seq=0 " not in line:
                    bench.require(f" boot={boot} " in line, "Unexpected sensor boot")
                if eligible and f" poll={n} " in line and line.startswith("DISPLAY state=LIVE "):
                    due, eligible = fetched + .82, False
            else:
                bench.require(not line.startswith("WIFI "), "Unexpected panel Wi-Fi event")
                continue
            record(line)
            if port is panel and line.startswith("DISPLAY state=") and " poll=24 " in line:
                bench.require(leases == sent == 2, "Incomplete interruptions")
                record("END polls=24")
                return
    raise SystemExit("Panel recovery timed out")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="panel USB digest")
    parser.add_argument("--monitor", required=True, help="Room Monitor USB digest")
    parser.add_argument("--source", type=IPv4Address, required=True)
    parser.add_argument("--boot", required=True, help="current Room Monitor boot ID")
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    bench.require(args.id != args.monitor, "Need two different USB digests")
    with serial_port(args.id) as panel, serial_port(args.monitor) as monitor, args.log.open("x", encoding="ascii") as log:
        time.sleep(.2)
        capture(panel, monitor, args.source, args.boot, log)
