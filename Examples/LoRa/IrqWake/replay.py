"""Check one complete Wio interrupt wake capture and return sleep times in trial order."""
import argparse
from pathlib import Path
import re


CARRIERS = {
    "s3-b2b": "chip=esp32s3 carrier=b2b",
    "c6-header": "chip=esp32c6 carrier=header",
}
# DIO1 routing, receiver timeout in ms, observed cause, DIO1 level, allowed sleep in us.
# A pending interrupt skips sleep. With routing off only the ESP timer can wake us.
TRIALS = (
    ("on", 150, "gpio", 1, 120_000, 230_000),
    ("off", 150, "timer", 0, 450_000, 550_000),
    ("on", 300, "gpio", 1, 270_000, 380_000),
    ("on", 150, "pending", 1, 0, 0),
) * 3


def verify(rows: list[str], carrier: str, elf: str) -> list[int]:
    if carrier not in CARRIERS or not re.fullmatch(r"[0-9a-f]{64}", elf):
        raise ValueError("Supply the carrier profile and full expected ELF SHA-256")
    if len(rows) != len(TRIALS) + 2 or rows[0] != f"IRQ begin {CARRIERS[carrier]} elf={elf}":
        raise ValueError("Check carrier, image and number of rows")

    times = []
    for index, (route, rx_ms, cause, level, minimum, maximum) in enumerate(TRIALS, start=1):
        expected = (rf"IRQ step={index} route={route} rx_ms={rx_ms} cause={cause} "
                    rf"elapsed_us=(0|[1-9][0-9]{{0,5}}) dio={level} irq=0200 clear=0")
        match = re.fullmatch(expected, rows[index])
        if not match:
            raise ValueError(f"Check wake cause and radio observations at step {index}")
        elapsed = int(match[1])
        if not minimum <= elapsed <= maximum:
            raise ValueError(f"Expected {minimum} to {maximum} us at step {index}")
        times.append(elapsed)

    end = re.fullmatch(r"IRQ end standby=rc stack=([1-9][0-9]{0,3})", rows[-1])
    if not end or int(end[1]) > 4096:
        raise ValueError("Check restored standby and stack headroom")
    return times


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--carrier", required=True, choices=CARRIERS)
    parser.add_argument("--elf", required=True)
    args = parser.parse_args()
    try:
        times = verify(args.capture.read_text(encoding="ascii").splitlines(), args.carrier, args.elf)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"{args.carrier} elapsed_us={times}")
