"""Run on the USB host with a dedicated C6, the Restart image and a blank test outbox."""
import argparse
import json
from pathlib import Path
import re
import sys
import time

from report import DELAYS_MS, DONE, PRIMED, RESET, checked, next_serial, report

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, serial_port

USB_CAUSE = "rst:0x15 (USB_UART_HPSYS),boot:"
FAULTS = ("Guru Meditation Error", "abort()", "assert failed", "Brownout detector", "CORRUPT HEAP", "Rebooting...")


def check_fault(row):
    if re.fullmatch(r"CUT fault=[0-9]{1,3}", row):
        raise SystemExit(f"{row} from Restart firmware")
    bench.require(not row.startswith(FAULTS), "C6 fault before expected reply")


def reply(port, *, boot=False, seconds=15):
    for row in bench.serial_lines(port, time.monotonic() + seconds):
        check_fault(row)
        if boot and row.startswith(USB_CAUSE):
            boot = False
            continue
        bench.require(not row.startswith("rst:") and (boot or not row.startswith("ESP-ROM:")),
                      "Unexpected C6 restart")
        if row.startswith("CUT"):
            bench.require(not boot, "Missing USB reset cause")
            return row
    raise SystemExit("Timed out waiting for C6")


def send(port, command):
    line = (command + "\n").encode("ascii")
    bench.require(port.write(line) == len(line), "Incomplete USB command")


def check_buffer(port):
    # usb_reset discards pending input. Inspect only what is already buffered
    # without waiting for an append result. A later message can still be lost.
    pending = port.in_waiting
    if pending:
        bench.require(pending <= 16384, "Unexpected USB burst before reset")
        for row in port.read(pending).decode("ascii", "replace").splitlines():
            check_fault(row)
            bench.require(not row.startswith(("CUT", "rst:", "ESP-ROM:")),
                          "Unexpected C6 output before reset")


def capture(port, elf, log):
    bench.require(re.fullmatch("[0-9a-f]{64}", elf), "Check ELF digest")

    def expect(line, *, boot=False, seconds=15):
        bench.require(reply(port, boot=boot, seconds=seconds) == line, f"Expected {line}")
        if boot:
            print(RESET, file=log)
        print(line, file=log, flush=True)

    time.sleep(.25)  # Let the USB driver finish opening before the first reset.
    bench.usb_reset(port, pulse_s=.020)
    expect(f"CUT ready elf={elf}", boot=True)
    send(port, "PRIME")
    expect(PRIMED, seconds=150)
    serial = 64
    for turn, delay in enumerate(DELAYS_MS, 1):
        time.sleep(.35)  # Keep the preceding USB response outside the timed interval.
        send(port, "GO")
        # Measure only from the return of write() to the call to usb_reset().
        # USB buffering can shift both operations relative to the flash call.
        start = time.monotonic_ns()
        if delay:
            time.sleep(delay / 1000)
        check_buffer(port)
        elapsed = (time.monotonic_ns() - start) // 1000
        bench.usb_reset(port, pulse_s=.020)
        print(f"HOST turn={turn} serial={serial} delay_ms={delay} elapsed_us={elapsed}", file=log)
        expect(f"CUT ready elf={elf}", boot=True)
        send(port, f"CHECK {serial}")
        row = reply(port)
        state, _, _ = checked(row, serial)
        print(row, file=log, flush=True)
        if turn < len(DELAYS_MS):
            send(port, "NEXT")
            serial = next_serial(serial, state)
            expect(f"CUT armed serial={serial} depth=63")
    send(port, "STOP")
    expect(DONE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="board digest from bench.py list")
    parser.add_argument("--elf", required=True, help="verified Restart ELF SHA-256")
    parser.add_argument("--log", required=True, type=Path, help="new output file")
    args = parser.parse_args()
    try:
        with args.log.open("x", buffering=1) as log, serial_port(args.id) as port:
            capture(port, args.elf, log)
        print(json.dumps(report(args.log, args.elf), indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot complete reset trial. {error}")
