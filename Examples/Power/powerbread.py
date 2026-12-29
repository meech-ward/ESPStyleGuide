"""Capture a bounded PowerBread v3 stream or convert one channel to a load trace."""
import argparse
import csv
from io import StringIO
import json
import math
from pathlib import Path
import re
import struct
import sys
import time


SYNC = b"\xaa\x55"
CONFIG = struct.Struct("<ffB")  # Two shunts in ohms, protocol version.
SAMPLE = struct.Struct("<ffffI")  # Bus and shunt volts for A then B, device ms.
OVERHEAD = 5
CONFIG_SIZE = CONFIG.size + OVERHEAD
SAMPLE_SIZE = SAMPLE.size + OVERHEAD


def checksum(data):
    # Match the firmware's MSB-first implementation over type, length and payload.
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (0x31 if crc & 0x80 else 0)) & 0xff
    return crc


def command(kind):
    body = bytes([kind, 0])
    return SYNC + body + bytes([checksum(body)])


START, ACK, STOP = command(0xc0), command(0xc1), command(0xc2)


def unpack(frame, kind, layout):
    if len(frame) != layout.size + OVERHEAD or frame[:4] != SYNC + bytes([kind, layout.size]):
        raise ValueError(f"expected one complete type {kind:#x} frame")
    if checksum(frame[2:-1]) != frame[-1]:
        raise ValueError("frame checksum mismatch")
    return layout.unpack_from(frame, 4)


def configuration(frame):
    a, b, version = unpack(frame, 0xfe, CONFIG)
    if version != 1:
        raise ValueError(f"unsupported XPB protocol version {version}")
    return a, b


def idle_line(port, header, deadline):
    """Recognize v3's text output only before the first binary measurement."""
    if not header.startswith((b"A: ", b"V0:")):
        return False
    line = header
    while len(line) < 150 and not line.endswith(b"\n"):
        if time.monotonic() >= deadline:
            return False
        byte = port.read(1)
        if not byte or not (32 <= byte[0] <= 126 or byte == b"\n"):
            return False
        line += byte
    value = rb"-?[0-9]+[.][0-9]{2}"
    fields = value + b"V " + value + b"mV " + value + b"mA " + value + b"mW"
    table = b"A: " + fields + rb" [|] B: " + fields
    csv_row = b",".join(label + value for label in (b"V0:", b"I0:", b"P0:", b"V1:", b"I1:", b"P1:"))
    return any(re.fullmatch(pattern + b"\n", line) for pattern in (table, csv_row))


def start_stream(port):
    # A previous reader may have closed before ACK. Firmware v3 ignores
    # START until the last of its three 500 ms configuration windows ends.
    prefix = SYNC + bytes([0xfe, CONFIG.size])
    started = time.monotonic()
    for attempt in range(2):
        if attempt and time.monotonic() >= started + 3:
            break
        port.write(START)
        window = b""
        while window != prefix:
            elapsed = time.monotonic() - started
            if elapsed >= 3:
                raise TimeoutError("no PowerBread configuration after START")
            if attempt == 0 and elapsed >= 1.6:
                break
            window = (window + port.read(1))[-4:]
        if window != prefix:
            continue

        config = prefix + port.read(CONFIG_SIZE - len(prefix))
        configuration(config)
        for _ in range(3):
            port.write(ACK)
            header = port.read(len(prefix))
            if header != prefix:
                # A delayed CONFIG from the abandoned session can be
                # followed by a complete idle row. No sample has begun.
                if attempt == 0 and idle_line(port, header, started + 3):
                    break
                return config, header
            retry = header + port.read(CONFIG_SIZE - len(header))
            if retry != config:
                raise ValueError("PowerBread configuration changed during startup")
        else:
            raise ValueError("too many PowerBread configuration frames")
    raise TimeoutError("no PowerBread configuration after START")


def capture(port, samples):
    """The port must have finite read and write timeouts. Return only a complete run."""
    try:
        config, header = start_stream(port)
        raw = bytearray(config)
        end = time.monotonic() + 2 + samples * 0.015
        for index in range(samples):
            frame = header + port.read(SAMPLE_SIZE - len(header))
            header = b""
            if len(frame) != SAMPLE_SIZE or time.monotonic() > end:
                raise TimeoutError(f"stream interrupted at sample {index + 1}")
            unpack(frame, 0x01, SAMPLE)
            raw.extend(frame)
        return bytes(raw)
    finally:
        port.write(STOP)


def readings(raw):
    for offset in range(CONFIG_SIZE, len(raw), SAMPLE_SIZE):
        yield unpack(raw[offset:offset + SAMPLE_SIZE], 0x01, SAMPLE)


def inspect(raw):
    """Inspect even an unloaded channel without turning signed offsets into consumption."""
    a, b = configuration(raw[:CONFIG_SIZE])
    rows = list(readings(raw))
    if len(rows) < 2:
        raise ValueError("need at least two frames")
    gaps = [right[4] - left[4] for left, right in zip(rows, rows[1:])]
    if min(gaps) <= 0:
        raise ValueError("device time did not advance")
    report = {"frames": len(rows), "duration_ms": rows[-1][4] - rows[0][4],
              "largest_gap_ms": max(gaps)}
    for name, shunt, index in (("A", a, 0), ("B", b, 2)):
        bus = [r[index] for r in rows]
        drop = [r[index + 1] * 1e6 for r in rows]
        if not math.isfinite(shunt) or shunt <= 0 or not all(map(math.isfinite, bus + drop)):
            raise ValueError(f"invalid sensor data or shunt on channel {name}")
        report[name] = {"configured_mohm": round(shunt * 1000, 5),
                        "bus_v": [round(min(bus), 5), round(max(bus), 5)],
                        "shunt_uv": [round(min(drop), 3), round(max(drop), 3)]}
    return report


def convert(raw, *, channel, shunt_mohm, max_gap_us):
    """Use the selected physical shunt as a check on the meter configuration."""
    from energy import HEADER, integrate

    if channel not in ("A", "B") or type(shunt_mohm) is not int or shunt_mohm <= 0:
        raise ValueError("choose channel A or B and a positive shunt in milliohms")
    selected = 0 if channel == "A" else 1
    ohms = configuration(raw[:CONFIG_SIZE])[selected]
    if not math.isclose(ohms * 1000, shunt_mohm, rel_tol=1e-6):
        raise ValueError(f"channel {channel} reports {ohms * 1000:g} mΩ, expected {shunt_mohm} mΩ")

    output = StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(HEADER)
    for a_bus, a_shunt, b_bus, b_shunt, ms in readings(raw):
        bus, shunt = (a_bus, a_shunt) if selected == 0 else (b_bus, b_shunt)
        writer.writerow([ms * 1000, bus, shunt * 1000 / ohms])

    # Apply the same time, voltage, current and gap contract before emitting any CSV.
    output.seek(0)
    integrate(output, max_gap_us=max_gap_us, confirmed_effects=0)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    live = actions.add_parser("capture", help="send START, ACK and STOP to one meter, emit binary")
    live.add_argument("--port", required=True)
    info = actions.add_parser("inspect", help="report configured shunts, ranges and frame timing")
    info.add_argument("raw", type=Path)
    offline = actions.add_parser("convert", help="validate saved frames and emit CSV")
    offline.add_argument("raw", type=Path)
    offline.add_argument("--channel", choices=("A", "B"), required=True)
    offline.add_argument("--shunt-mohm", type=int, required=True)
    offline.add_argument("--max-gap-us", type=int, required=True)
    for action in (live, info, offline):
        action.add_argument("--samples", type=int, required=True, help="expected number of data frames")
    args = parser.parse_args()
    if not 2 <= args.samples <= 60_000:
        parser.error("choose 2 to 60000 samples")
    try:
        if args.action == "capture":
            if sys.stdout.isatty():
                parser.error("redirect binary output to a new file")
            import serial
            with serial.Serial(args.port, 115200, timeout=0.5, write_timeout=0.5, exclusive=True) as port:
                port.reset_input_buffer()
                raw = capture(port, args.samples)
            sys.stdout.buffer.write(raw)
        else:
            expected = CONFIG_SIZE + args.samples * SAMPLE_SIZE
            with args.raw.open("rb") as source:
                raw = source.read(expected + 1)
            if len(raw) != expected:
                parser.error(f"expected one configuration and {args.samples} samples")
            if args.action == "inspect":
                print(json.dumps(inspect(raw), allow_nan=False, indent=2))
                return
            sys.stdout.write(convert(raw, channel=args.channel, shunt_mohm=args.shunt_mohm,
                                     max_gap_us=args.max_gap_us))
    except (OSError, ValueError, ImportError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
