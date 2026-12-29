"""Check one complete Wio sleep capture and return ready times in trial order."""
import argparse
from pathlib import Path
import re


CARRIERS = {
    "s3-b2b": "chip=esp32s3 carrier=b2b",
    "c6-header": "chip=esp32c6 carrier=header",
}
# Mode, packet type before sleeping, packet type read back on wake.
TRIALS = (("warm", 1, 1), ("cold", 1, 0), ("warm", 0, 0), ("cold", 0, 0)) * 3


def verify(rows: list[str], carrier: str, elf: str) -> tuple[list[int], list[int]]:
    if carrier not in CARRIERS or not re.fullmatch(r"[0-9a-f]{64}", elf):
        raise ValueError("Supply the carrier profile and full expected ELF SHA-256")
    if len(rows) != len(TRIALS) + 2 or rows[0] != f"NAP begin {CARRIERS[carrier]} elf={elf}":
        raise ValueError("Check carrier, image and number of rows")

    warm_us, cold_us = [], []
    for index, (mode, before, after) in enumerate(TRIALS, start=1):
        expected = (rf"NAP step={index} mode={mode} before={before} busy=11 "
                    rf"ready_us=([1-9][0-9]{{0,5}}) status=22 after={after}")
        match = re.fullmatch(expected, rows[index])
        if not match or int(match[1]) > 100_000:
            raise ValueError(f"Check sleep and wake observations at step {index}")
        times = warm_us if mode == "warm" else cold_us
        times.append(int(match[1]))

    end = re.fullmatch(r"NAP end standby=rc type=1 stack=([1-9][0-9]{0,3})", rows[-1])
    if not end or int(end[1]) > 4096:
        raise ValueError("Check restored LoRa standby and stack headroom")
    return warm_us, cold_us


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--carrier", required=True, choices=CARRIERS)
    parser.add_argument("--elf", required=True)
    args = parser.parse_args()
    try:
        warm, cold = verify(args.capture.read_text(encoding="ascii").splitlines(), args.carrier, args.elf)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"{args.carrier} warm_us={warm} cold_us={cold}")
