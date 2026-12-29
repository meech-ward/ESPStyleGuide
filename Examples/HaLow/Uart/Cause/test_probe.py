"""Compare the original and patched exchanges with a simulated clock and modem."""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay import require


CASES = {
    "badheader": ("badheader", 0, 0, 0),
    "longline": ("longline", 0, 192, 0),
    "partialline": ("partialline", 0, 6, 0),
    "partialframe": ("partialframe", 0, 6, 24),
    "lateframe": ("lateframe", 0, 0, 0),
    "lateline": ("lateline", 0, 0, 0),
    "strayok": ("strayok", 0, 0, 0),
    "strayerror": ("strayerror", 0, 0, 0),
    "prompt": ("partialline", 1, 1, 0),
    "receipt": ("partialline", 2, 1, 0),
    "receiptframe": ("partialframe", 2, 3, 24),
}


def compare(directory, suite, variant):
    probe = suite == "probe"
    original = (directory / f"{suite}.baseline.txt").read_text()
    if variant == "slower":
        # Only the two turnaround probes should see an extra 80 ms.
        require(original.count("elapsed=1040000\n") == 2, "Missing turnaround")
        original = original.replace("elapsed=1040000\n", "elapsed=1120000\n")
    filtered = []
    observed = set()
    active = None
    for line in (directory / f"{suite}.{variant}.txt").read_text().splitlines():
        if line.startswith("CASE "):
            active = line.split()[1]
        if " over_us=" not in line:
            filtered.append(line)
            continue
        require(len(line) + 2 < 160 and re.fullmatch(r"WIRE [a-z]+(?: [a-z_]+=[0-9]+)+", line),
                "Recorder cannot accept diagnostic")
        if probe:
            require(active in CASES and active not in observed, "Unexpected cause")
            observed.add(active)
            name, stage, used, n = CASES[active]
            over = 7 if name.startswith("late") else 0
            require(line == f"WIRE {name} stage={stage} buffered={used} expected={n} pending=0 over_us={over}",
                    f"Wrong diagnostic for {active}")
    require(filtered == original.splitlines(), "Trace, number of writes or virtual deadline changed")
    if probe:
        require(observed == set(CASES) and original.count("CASE ") == 18, "Missing case")


if __name__ == "__main__":
    work = Path(sys.argv[1])
    compare(work, "existing", "diagnostic")
    compare(work, "probe", "diagnostic")
    compare(work, "probe", "slower")
    print("UART diagnostic passed 18 probes at both turnarounds and the original 40 ms simulation.")
