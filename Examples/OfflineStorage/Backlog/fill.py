"""Arm the separate Preload image once, after matching its identity and destination."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, serial_port


def destination(pem):
    digest = sha256(pem.replace(b"\r\n", b"\n")).hexdigest()
    return sha256(("telemetry.test/" + digest).encode("ascii")).hexdigest()[:16]


def load(port, lines, elf, target, boot, log):
    bench.require(re.fullmatch("[0-9a-f]{16}", boot) and int(boot, 16), "Choose a new nonzero test identity")
    started = armed = False
    for row in lines:
        if row.startswith("rst:0x15 (USB_UART_HPSYS),boot:"):
            bench.require(not started, "Unexpected second reset")
            started = True
        elif started and row.startswith("PRELOAD ready "):
            bench.require(not armed and row == f"PRELOAD ready elf={elf} destination={target}",
                          "Verify preloader and receiver")
            print(row, file=log, flush=True)
            port.write(f"FILL {boot} 3969\n".encode())
            armed = True
        elif started and row.startswith("PRELOAD "):
            bench.require(armed and re.fullmatch(f"PRELOAD complete boot={boot} count=3969 depth=3969 us=[1-9][0-9]*",
                                                  row), "Preload failed. Inspect the outbox before continuing")
            print(row, file=log, flush=True)
            return
        elif started and row.startswith(("rst:", "ESP-ROM:", "Guru Meditation Error", "abort()")):
            raise SystemExit("Preload interrupted")
    raise SystemExit("No complete preload confirmation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True)
    parser.add_argument("--elf", required=True, help="Preload ELF SHA-256")
    parser.add_argument("--ca", required=True, type=Path, help="public recorder CA used for both builds")
    parser.add_argument("--seed", required=True, help="new 16-digit lowercase hexadecimal boot token")
    parser.add_argument("--log", required=True, type=Path)
    args = parser.parse_args()
    bench.require(re.fullmatch("[0-9a-f]{64}", args.elf), "Invalid preload image digest")
    target = destination(args.ca.read_bytes())
    with serial_port(args.id) as port, args.log.open("x") as log:
        bench.usb_reset(port)
        load(port, bench.serial_lines(port, time.monotonic() + 150), args.elf, target, args.seed, log)
