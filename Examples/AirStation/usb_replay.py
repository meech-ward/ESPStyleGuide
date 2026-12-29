"""Check complete C6 AirStation USB captures, optionally following one deliberate reset."""
import argparse
from pathlib import Path
import re


TARGET = "AIR target=esp32c6 sda=22 scl=23 address=0x62"
SAMPLE = re.compile(r"AIR sample=([1-6]) elapsed_ms=([1-9][0-9]*) co2_ppm=([1-9][0-9]*) "
                    r"temp_c=(-?[0-9]+\.[0-9]{2}) rh_pct=([0-9]+\.[0-9]{2})")
PREAMBLE = re.compile(r"# .*|Chip type: +ESP32-C6\S* \(QFN32\) \(revision v[0-9.]+\)|"
                      r"Detected flash size: 4MB|Hard resetting via RTS pin\.\.\.|Hash of data verified\.")


def read_sample(line, sequence, previous_ms):
    row = SAMPLE.fullmatch(line)
    if not row or int(row[1]) != sequence:
        raise ValueError(f"Expected AIR sample={sequence}, got {line!r}")
    elapsed, ppm, temp, rh = int(row[2]), int(row[3]), float(row[4]), float(row[5])
    # Indoor smoke-test limits. A skipped five-second conversion can still meet the reader's 12 s deadline.
    if not 4_000 <= elapsed - previous_ms <= 6_000:
        raise ValueError(f"Unexpected conversion interval at sample {sequence}: {elapsed - previous_ms} ms")
    if not (250 <= ppm <= 10_000 and 0 <= temp <= 60 and 0 <= rh <= 100):
        raise ValueError(f"Implausible bench reading: {line}")
    return elapsed, ppm, temp, rh


def verify(text, *, boots=3, elf=None, interrupt=False):
    lines = iter(text.splitlines())

    def expect(label):
        line = next(lines, None)
        if line != label:
            raise ValueError(f"Expected {label!r}, got {line!r}")

    line = next(lines, "")
    while PREAMBLE.fullmatch(line):
        line = next(lines, "")
    flash = re.fullmatch(r"FLASH verified elf=([0-9a-f]{64})", line)
    if not flash or (elf is not None and flash[1] != elf):
        raise ValueError("Missing or incorrect flashed ELF digest")
    if boots < 1:
        raise ValueError("Expected at least one complete boot")

    interrupted_ms = None
    if interrupt:
        expect("INTERRUPT after_sample=1")
        expect(TARGET)
        interrupted_ms = read_sample(next(lines, ""), 1, 0)[0]
        expect("RESET")

    first, intervals, readings = [], [], []
    for boot in range(1, boots + 1):
        expect(f"BOOT {boot}")
        expect(TARGET)
        previous = 0
        for sequence in range(1, 7):
            elapsed, ppm, temp, rh = read_sample(next(lines, ""), sequence, previous)
            if sequence == 1:
                first.append(elapsed)
            else:
                intervals.append(elapsed - previous)
            previous = elapsed
            readings.append((ppm, temp, rh))
        expect("AIR PASS")
    if next(lines, None) is not None:
        raise ValueError("Unexpected output after the final AIR PASS")

    def bounds(values):
        return min(values), max(values)

    co2, temperatures, humidity = zip(*readings)
    return dict(elf=flash[1], interrupted_ms=interrupted_ms, first_ms=first,
                interval_ms=bounds(intervals), co2_ppm=bounds(co2),
                temp_c=bounds(temperatures), rh_pct=bounds(humidity))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--boots", type=int, default=3, help="expected complete boots (default 3)")
    parser.add_argument("--elf", help="expected SHA-256 of the application ELF")
    parser.add_argument("--interrupt", action="store_true", help="require a reset after the first reading")
    args = parser.parse_args()
    try:
        result = verify(args.capture.read_text(), boots=args.boots, elf=args.elf, interrupt=args.interrupt)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.interrupt:
        print(f"Interrupted after sample 1 at {result['interrupted_ms']} ms")
    label = "boot" if args.boots == 1 else "boots"
    print(f"{args.boots} complete {label}, {6 * args.boots} readings, ELF {result['elf']}")
    first = result["first_ms"]
    print(f"Start to first sample {min(first)}–{max(first)} ms, by boot {first}")
    for name in ("interval_ms", "co2_ppm", "temp_c", "rh_pct"):
        low, high = result[name]
        print(f"{name}={low}–{high}")
