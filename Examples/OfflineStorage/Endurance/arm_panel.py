"""Join the dedicated trace panel first. Keep its USB reader through the whole trial."""
import argparse
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import re
import sys
import time

from run import bench, serial_port

RESET = "rst:0x15 (USB_UART_HPSYS),boot:"
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def check(line):
    bench.require(not line.startswith(("rst:", "ESP-ROM:", "WIFI READY", "WIFI source=invalid",
                                       "DISPLAY halted", "Guru Meditation", "abort()", "assert failed",
                                       "Brownout", "Rebooting")), "Check the panel or its USB connection")


def join(port, elf, ssid, secret):
    bench.require(re.fullmatch("[a-f0-9]{64}", elf) and re.fullmatch("[ -~]{1,32}", ssid),
                  "Check the panel ELF digest and SSID")
    ready = f"WIFI READY target=esp32c6 app=air_display elf={elf}"
    bench.usb_reset(port)
    stage = "reset"
    for line in bench.serial_lines(port, time.monotonic() + 60):
        if stage == "reset":
            if line.startswith(RESET):
                stage = "identify"
            continue
        if line.startswith("WIFI READY ") and stage in ("identify", "lease"):
            bench.require(line == ready, "Wrong trace panel image")
            if stage == "identify":
                print(ready, flush=True)
                bench.send_join(port, dict(ssid=ssid, build=dict(elf=elf)), secret, line)
                stage = "lease"
            continue
        check(line)
        if stage == "lease" and line.startswith("WIFI ip="):
            port.write(b"\nSTATUS\n")
            stage = "status"
        elif stage == "status" and line.startswith("WIFI status=ESP_OK "):
            return
    raise SystemExit("Panel failed to confirm reset, image, lease and station status")


def target(lines):
    boot = address = None
    serving = False
    for line in lines:
        if row := re.fullmatch(r"ROOM boot=([0-9a-f]{16}) storage=0 station=0 elf=[a-f0-9]{64}", line):
            bench.require(not boot and int(row[1], 16), "Unexpected monitor boot")
            boot = row[1]
        elif line.startswith("WIFI ip="):
            address = IPv4Address(line[8:])
            bench.require(any(address in net for net in PRIVATE), "Expected the isolated monitor address")
        elif line == "ROOM HTTP status=0 port=80":
            serving = True
        elif line.startswith("WIFI disconnected"):
            raise SystemExit("Missed initial monitor connection")
    if boot and address and serving:
        return address, boot


def wait_for_monitor(port, path):
    # A fresh capture must start after the panel confirms its own lease.
    bench.require(not path.exists(), "Start the panel first with a new monitor path")
    print("ARMED", flush=True)
    for line in bench.serial_lines(port, time.monotonic() + 600):
        check(line)
        if path.exists():
            with path.open("rb") as source:
                data = source.read(32_768)
            bench.require(len(data) < 32_768, "Missed monitor startup")
            rows = data.split(b"\n")[:-1]  # A partial lease is not a usable address.
            if result := target([row.decode("ascii") for row in rows]):
                return result
    raise SystemExit("Missing monitor boot, lease or HTTP service")


def observe(port, log, address, boot, complete=None):
    port.write(f"\nSOURCE {address}\n".encode())
    start = time.monotonic()
    selected = live = False
    for line in bench.serial_lines(port, start + 12 * 3600 + 1200):
        check(line)
        bench.require(live or time.monotonic() < start + 35, "No early live panel observation")
        if line == "WIFI source=ok":
            bench.require(not selected, "Unexpected second selection")
            selected = True
        elif selected and line.startswith(("DISPLAY state=", "POLL n=")):
            print(line, file=log, flush=True)
            if line.startswith("DISPLAY state=LIVE "):
                bench.require(f" boot={boot} " in line, "Unexpected monitor on the panel")
                if not live:
                    print("LIVE", flush=True)
                    live = True
        if live and complete is not None and complete.exists():
            return
    bench.require(live and complete is None, "Panel capture ended before completion")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="display board digest")
    parser.add_argument("--elf", required=True, help="verified trace panel image")
    parser.add_argument("--ssid", required=True)
    parser.add_argument("--monitor", type=Path, required=True, help="new path run.py will create")
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--complete", type=Path, help="optional marker created after the final drain")
    args = parser.parse_args()
    bench.require(not args.monitor.exists() and (not args.complete or not args.complete.exists()),
                  "Use new paths for this trial")
    with serial_port(args.id) as port, args.log.open("x", encoding="ascii") as log:
        time.sleep(.25)
        join(port, args.elf, args.ssid, sys.stdin.buffer)
        destination, token = wait_for_monitor(port, args.monitor)
        observe(port, log, destination, token, args.complete)
