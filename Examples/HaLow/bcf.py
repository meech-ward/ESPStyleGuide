"""Check the converted board file actually embedded in a HaLow application."""
import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

# Morse Micro mbin.h and convert-bin-to-mbin.py use little-endian TLVs.
HEADER = struct.Struct("<HH")
MAGIC = HEADER.pack(0x8000, 4) + b"MMBC"
BOARD, REGION, END = 0x8100, 0x8101, 0x8F00
METADATA = (0x8102, 0x8103, 0x8104)  # Description, build and chip data.


def inspect(app: bytes, bcf: bytes) -> tuple[str, ...]:
    """List region tags. The SDK still has to validate calibration data at boot."""
    if not bcf.startswith(MAGIC):
        raise ValueError("Expected a converted MMBC board file")
    if app.count(MAGIC) != 1 or bcf not in app:
        raise ValueError("Expected one embedded board file matching the supplied MBIN")

    codes = []
    offset = len(MAGIC)
    while offset + HEADER.size <= len(bcf):
        kind, size = HEADER.unpack_from(bcf, offset)
        first = offset == len(MAGIC)
        offset += HEADER.size
        if kind == END:
            if size or offset != len(bcf) or not codes:
                raise ValueError("Invalid end marker or empty regulatory table")
            return tuple(codes)
        if not size or size % 4 or offset + size > len(bcf):
            raise ValueError("Invalid MBIN field length")
        if first:
            if kind != BOARD:
                raise ValueError("Expected board configuration before regions")
        elif kind == REGION:
            tag = bcf[offset:offset + 4]
            if size <= 4 or not re.fullmatch(rb"[A-Z]{2}\0\0", tag):
                raise ValueError("Invalid or empty regulatory section")
            code = tag[:2].decode("ascii")
            if code in codes:
                raise ValueError(f"Duplicate regulatory section for {code}")
            codes.append(code)
        elif kind not in METADATA:
            raise ValueError(f"Unexpected MBIN field {kind:#06x}")
        offset += size
    raise ValueError("Missing end marker")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="ESP-IDF application .bin")
    parser.add_argument("bcf", type=Path, help="converted board file .mbin")
    parser.add_argument("--require", metavar="CC", help="fail if this exact region is absent")
    args = parser.parse_args()
    try:
        app = args.app.read_bytes()
        bcf = args.bcf.read_bytes()
        codes = inspect(app, bcf)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print("App SHA-256", hashlib.sha256(app).hexdigest())
    print("BCF SHA-256", hashlib.sha256(bcf).hexdigest())
    print("Embedded regions", *codes, flush=True)
    if args.require is not None and args.require not in codes:
        sys.exit(f"Missing regulatory section for {args.require}")


if __name__ == "__main__":
    main()
