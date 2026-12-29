"""Check one complete 16 MB Plus UART stall capture."""
import argparse
from pathlib import Path
import re


def verify(rows, elf):
    if not re.fullmatch(r"[0-9a-f]{64}", elf):
        raise ValueError("Supply the expected ELF SHA-256")
    if len(rows) != 6 or rows[0] != f"BACKLOG begin rx=44 baud=9600 timeout_ms=3000 elf={elf}":
        raise ValueError("Wrong firmware, incomplete trial or extra rows")

    observations = []
    for index, capacity in enumerate((2048, 8192)):
        first = re.fullmatch(
            rf"BACKLOG pause ring={capacity} before=(?:fix|no_fix|estimated) reports=3 "
            r"initial_ms=([1-9][0-9]{0,3}) stalled_ms=([0-9]{4}) after=timeout "
            r"buffered=([1-9][0-9]{0,3}) full=(0|[1-9][0-9]?) overflow=(0|[1-9][0-9]?) other=0",
            rows[1 + index * 2])
        if not first:
            raise ValueError(f"Missing three reports, expiry or backlog for {capacity}")
        _, stalled, buffered, full, overflow = map(int, first.groups())
        if not 5000 <= stalled <= 5100 or buffered > capacity or full + overflow > 96:
            raise ValueError(f"Invalid stall, ring or event counts for {capacity}")

        last = re.fullmatch(
            rf"BACKLOG recover ring={capacity} reset=waiting state=(?:fix|no_fix|estimated) "
            r"reports=1 recovery_ms=([1-9][0-9]{0,3})", rows[2 + index * 2])
        if not last or int(last[1]) >= 6000:
            raise ValueError(f"Expected a fresh report after flushing {capacity}")
        observations.append((buffered, full, overflow, int(last[1])))

    end = re.fullmatch(r"BACKLOG end stack=([1-9][0-9]{0,3})", rows[-1])
    if not end or int(end[1]) > 4096:
        raise ValueError("Missing end or impossible stack observation")
    return observations


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--elf", required=True)
    args = parser.parse_args()
    try:
        results = verify(args.capture.read_text(encoding="ascii").splitlines(), args.elf)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    for capacity, (buffered, full, overflow, latency) in zip((2048, 8192), results):
        print(f"ring={capacity} buffered={buffered} full={full} overflow={overflow} recovery_ms={latency}")
