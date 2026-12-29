"""Check a complete six-line SLOT report against the sampling policy."""
import argparse
from pathlib import Path
import re


SLOTS = ((100, 0), (500, 0), (1000, 0), (100, 2))
OFFSET = r"(0|-?[1-9][0-9]{0,18})"


def decision(step, row, target_ms, ticks, margin):
    match = re.fullmatch(
        rf"SLOT step={step} target_ms={target_ms} delay_ticks={ticks} "
        rf"first_us=([1-9][0-9]{{0,6}}) delta_us={OFFSET} "
        rf"retry_us=(0|[1-9][0-9]{{0,6}}) retry_delta_us={OFFSET} "
        r"result=(ready|short|early|late)", row)
    if not match:
        raise ValueError(f"Invalid observation at step {step}")

    first, delta, retry, last = map(int, match.groups()[:4])
    target = target_ms * 1000
    if not target - 1000 <= first <= target or not 0 < first + delta < 2**63:
        raise ValueError(f"Invalid first wait at step {step}")

    # Each offset uses the original due instant. Only the first return
    # can ask for a retry. Its target can be inside the same window.
    if delta <= -1000:
        if retry != margin - delta or not 0 < last - delta < 2**63:
            raise ValueError(f"Invalid second wait at step {step}")
        offset = last
    else:
        if retry or last:
            raise ValueError(f"Unexpected retry at step {step}")
        offset = delta

    if offset < 0:
        expected = "early" if retry else "short"
    else:
        expected = "ready" if offset < 2000 else "late"
    if match[5] != expected or (ticks and expected != "late"):
        raise ValueError(f"Wrong sampling decision or missing forced delay at step {step}")
    return expected


def verify(rows: list[str], elf: str, margin: int = 0) -> list[str]:
    if not re.fullmatch("[a-f0-9]{64}", elf):
        raise ValueError("Supply the expected lowercase ELF SHA-256")
    if margin not in (0, 1000):
        raise ValueError("Invalid retry target")
    if len(rows) != 6 or rows[0] != f"SLOT begin margin_us={margin} elf={elf}":
        raise ValueError("Need one complete report from the selected image")
    end = re.fullmatch(r"SLOT end stack=([1-9][0-9]{0,3})", rows[-1])
    if not end or int(end[1]) > 4096:
        raise ValueError("Missing or impossible stack observation")
    return [decision(i, rows[i], target, ticks, margin)
            for i, (target, ticks) in enumerate(SLOTS, start=1)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--mid", action="store_true", help="expect the 1000 us retry margin")
    args = parser.parse_args()
    try:
        data = args.trace.read_bytes().decode("ascii").replace("\r\n", "\n")
        outcomes = verify(data.removesuffix("\n").split("\n"), args.elf, 1000 if args.mid else 0)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("SLOT verified", *outcomes)
