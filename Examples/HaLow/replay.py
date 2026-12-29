"""Validate one complete porting_assistant report for the Seeed MM6108 profile."""

import re
import sys
from pathlib import Path


def check(report: str) -> tuple[str, int]:
    text = re.sub(r"\x1b\[[0-9;]*m", "", report.replace("\r\n", "\n"))
    if not text.endswith("\n") or re.search(r"[^\t\n -~]", text):
        raise ValueError("Incomplete line or unexpected control character")
    lines = iter(" ".join(line.split()) for line in text.split("\n") if line.strip())

    def expect(row: str):
        if next(lines, None) != row:
            raise ValueError(f"Expected {row!r}")

    def number(label: str) -> int:
        match = re.fullmatch(re.escape(label) + r": ([1-9][0-9]{0,9})", next(lines, ""))
        if not match or int(match[1]) > 0xFFFFFFFF:
            raise ValueError(f"Missing or invalid {label}")
        return int(match[1])

    expect("MM-IoT-SDK Porting Assistant")
    expect("----------------------------")
    expect("Memory allocation [ PASS ]")
    expect("Memory reallocation [ PASS ]")
    expect("Passage of time [ PASS ]")
    expect("Task creation and preemption [ PASS ]")
    expect("WLAN HAL initialisation")
    expect("Hard reset device")
    expect("SDIO/SPI Startup [ PASS ]")
    expect("Read chip id from the MM chip [ PASS ]")
    chip = re.fullmatch(r"Detected mm6108 chip ID (0x00000[234]06)", next(lines, ""))
    if not chip:
        raise ValueError("Expected a recognized MM6108 ID")
    expect("Verify BUSY pin [ SKIP ]")
    expect("CONFIG_HALOW_PS_MODE disabled. Skipping BUSY pin.")
    expect("Bulk write/read into the MM chip [ PASS ]")
    expect("Raw throughput test [ PASS ]")
    expect("Note: This will not be the final WLAN TPUT. See test step for more info.")
    elapsed = number("Time spent (ms)")
    count = number("Transaction count")
    size = number("Bytes xferred")
    rate = number("Raw TPUT (kbit/s)")
    # The vendor loop runs while now <= start + 2500 ms. Each iteration writes and reads.
    if elapsed <= 2500 or size != count * 2 * 1496:
        raise ValueError("Inconsistent SPI duration or transaction count")
    if size * 8 > 0xFFFFFFFF or rate != size * 8 // elapsed:
        raise ValueError("Invalid SPI rate")
    expect("Validate MM firmware [ PASS ]")
    expect("Validate BCF [ PASS ]")
    expect("13 total test steps. 10 passed, 0 failed, 2 no result, 1 skipped")
    if next(lines, None) is not None:
        raise ValueError("Extra data after the summary")
    return chip[1], rate


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 replay.py REPORT")
    try:
        chip_id, bus_rate = check(Path(sys.argv[1]).read_bytes().decode("ascii"))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(f"MM6108 report OK, chip {chip_id}, SPI {bus_rate} kbit/s")
