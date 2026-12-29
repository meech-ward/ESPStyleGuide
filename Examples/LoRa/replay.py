"""Verify one complete WIO capture against the expected build and ELF digest."""
import argparse
from pathlib import Path
import re


PROFILES = {
    "c6-header": "chip=esp32c6 carrier=header reset=2 busy=21 cs=22",
    "s3-b2b": "chip=esp32s3 carrier=b2b reset=42 busy=40 cs=41",
}
PROFILES["plus-b2b"] = PROFILES["s3-b2b"]
STEPS = ("standby-rc", "standby-status", "set-gfsk", "check-gfsk", "set-lora", "check-lora")


def verify(lines, profile, elf):
    if not re.fullmatch("[0-9a-f]{64}", elf):
        raise ValueError("Supply the full expected ELF SHA-256")
    if len(lines) != len(STEPS) + 2 or lines[0] != f"WIO begin {PROFILES[profile]} elf={elf}":
        raise ValueError("Check profile, image and number of rows")
    for name, line in zip(STEPS, lines[1:]):
        match = re.fullmatch(rf"WIO step={name} rx=([0-9a-f]{{6}}) result=ok", line)
        if not match:
            raise ValueError(f"Expected a successful {name}")
        _, status, payload = bytes.fromhex(match[1])
        if name in ("check-gfsk", "check-lora", "standby-status"):
            if status & 0x70 != 0x20 or status & 0x0e in (6, 8, 10):
                raise ValueError(f"Bad standby status at {name}")
        expected = 1 if name == "check-lora" else 0
        if payload != expected:
            raise ValueError(f"Bad readback or padding at {name}")
    if lines[-1] != "WIO ready mode=standby-rc type=lora":
        raise ValueError("Missing final ready row")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--profile", required=True, choices=PROFILES)
    parser.add_argument("--elf", required=True)
    args = parser.parse_args()
    try:
        verify(args.capture.read_text(encoding="ascii").splitlines(), args.profile, args.elf)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("One complete standby probe, GFSK and LoRa readbacks matched")
