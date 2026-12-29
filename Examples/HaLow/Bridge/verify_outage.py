"""Replay the three recorded LILYGO AP withdrawals and the separate manual recovery."""
import argparse
import json
from pathlib import Path
import re

import replay
from run_pair import require


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "results" / "physical"
IMAGE = HERE.parent / "Uart" / "results" / "image.json"
ROLES = ("ap", "sta")
PROFILES = "".join(
    f"{role} profile version=1.6.4.3-28977 bw=2MHz channels=9080,9160,9240 key=WPA-PSK power=6 mcs=255\n"
    for role in ROLES
)
CONNECTED = "pair connected freq=9080\n"


def prompts(elf):
    require(re.fullmatch("[0-9a-f]{64}", elf), "Invalid UART image digest")
    return "".join(f"{role} UART READY rx=4 tx=5 baud=115200 elf={elf}\n" for role in ROLES)


def check(combined, wired, elf, *, partial=False):
    usb = prompts(elf)
    isolation = replay.check(wired, "isolated")
    prefix = (usb + PROFILES + CONNECTED + "pair disconnected\noffline begin seconds=18\n"
              + isolation + "\nwired check passed\n")
    require(combined.startswith(prefix), "Expected association, withdrawal and both wired checks")
    tail = combined[len(prefix):]
    if partial:
        # The first recorder ended at the AP prompt. No second disconnect
        # observation, elapsed time or rejoin is available from that attempt.
        require(tail == usb.partition("\n")[0] + "\n", "Unexpected end of partial capture")
        return None

    before = usb + "pair disconnected\noffline end us="
    require(tail.startswith(before), "Expected both USB prompts and second disconnect check")
    elapsed, newline, after = tail[len(before):].partition("\n")
    require(re.fullmatch("[1-9][0-9]*", elapsed) and int(elapsed) >= 18_000_000,
            "Invalid or short hold")
    require(newline and after == CONNECTED + PROFILES + usb + "pair idle\n",
            "Incomplete rejoin, changed profile or extra output")
    return int(elapsed)


def check_recovery(held, resume, elf):
    replay.check(held, "isolated")
    usb = prompts(elf)
    require(resume == usb + PROFILES + CONNECTED + PROFILES + usb + "pair idle\n",
            "Incomplete manual resume or changed profile")


def verify(directory):
    def read(name):
        return (directory / f"{name}.txt").read_bytes().decode("ascii")

    elf = json.loads(IMAGE.read_bytes())["elf"]
    check(read("cut1-combined"), read("cut1-wired"), elf, partial=True)
    check_recovery(read("held1"), read("resume1"), elf)
    durations = []
    for name in ("cut2", "cut3"):
        elapsed = check(read(name + "-combined"), read(name + "-wired"), elf)
        durations.append(elapsed)
    # The combined records here differ only by elapsed time.
    require(durations[0] != durations[1], "Duplicate combined outage capture")
    return ("cut1 isolated, incomplete, no recorded rejoin\n"
            "held1 isolated, separate resume1 associated at 908 MHz\n"
            f"cut2 isolated, hold {durations[0]} us, rejoined at 908 MHz\n"
            f"cut3 isolated, hold {durations[1]} us, rejoined at 908 MHz")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=ARCHIVE)
    try:
        print(verify(parser.parse_args().directory))
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Outage replay failed: {error}\n")
