"""Reset the dedicated sensor C6, provision over USB and collect one synthetic upload trial."""
import argparse
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, serial_port


def record(port, lines, args, secret, output):
    address = args.receiver
    bench.require(any(address in IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")),
                  "Use the isolated bench network")
    bench.require(re.fullmatch(r"[0-9a-f]{64}", args.elf) and re.fullmatch(r"[\x20-\x7e]{1,32}", args.ssid),
                  "Check firmware digest and test SSID")
    stage = "reset"
    bench.usb_reset(port)
    for line in lines:
        if stage == "reset":
            if line.startswith("rst:0x15 (USB_UART_HPSYS),boot:"):
                stage = "time"
            continue
        bench.require(not line.startswith(("rst:", "ESP-ROM:", "Guru Meditation Error", "assert failed:",
                                           "abort() was called", "Brownout detector", "Rebooting...",
                                           "TIME invalid", "WIFI invalid", "WIFI disconnected", "BURST FAIL")),
                      f"Device or link interrupted during {stage}")
        if line == "TIME READY":
            bench.require(stage in ("time", "confirm"), "Unexpected clock prompt")
            if stage == "time":
                port.write(f"\nCLOCK {int(time.time())}\n".encode())
                stage = "confirm"
        elif line == "TIME OK":
            bench.require(stage == "confirm", "Unexpected time")
            stage = "join"
        elif line.startswith("WIFI READY "):
            bench.require(stage in ("join", "lease") and
                          line == f"WIFI READY target=esp32c6 app=burst elf={args.elf}", "Wrong application")
            if stage == "join":
                print(line, file=output)
                bench.send_join(port, dict(ssid=args.ssid, build=dict(elf=args.elf)), secret, line)
                stage = "lease"
        elif line.startswith("WIFI ip="):
            bench.require(stage == "lease" and re.fullmatch(r"WIFI ip=[0-9.]+", line), "Unexpected lease")
            port.write(f"\nSOURCE {address}\n".encode())
            stage = "source"
        elif line.startswith("WIFI source="):
            bench.require(stage == "source" and line == "WIFI source=ok", "Check destination")
            stage = "begin"
        elif line.startswith("BURST boot="):
            bench.require(stage == "begin" and re.fullmatch(r"BURST boot=[a-f0-9]{16} groups=16 size=12", line),
                          "Unexpected run")
            print(line, file=output)
            stage = "transfer"
        elif line.startswith("PUT "):
            bench.require(stage == "transfer" and re.fullmatch(r"PUT [a-z0-9_= ]+", line), "Unexpected PUT")
            print(line, file=output)
        elif line == "BURST PASS":
            bench.require(stage == "transfer", "Unexpected completion")
            print(line, file=output)
            return
    raise SystemExit(f"Missing completion during {stage}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--receiver", type=IPv4Address, required=True)
    parser.add_argument("--ssid", required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    with serial_port(args.id) as port, args.log.open("x", buffering=1) as output:
        record(port, bench.serial_lines(port, time.monotonic() + 420), args, sys.stdin.buffer, output)
