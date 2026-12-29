"""Check the three physical runs, USB control and coordinator timeline offline."""
from hashlib import sha256
import json
from pathlib import Path
import re

from replay import check, require


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "results"
IMAGE = HERE.parents[1] / "Uart/results/image.json"


def read(stem):
    return (ARCHIVE / f"{stem}.txt").read_bytes().decode("ascii")


def control():
    elf = json.loads(IMAGE.read_bytes())["elf"]
    require(re.fullmatch("[0-9a-f]{64}", elf), "Bad image identity")
    roles = ("ap", "sta")
    boot = "".join(f"{role} UART READY rx=4 tx=5 baud=115200 elf={elf}\n" for role in roles)
    profile = "".join(
        f"{role} profile version=1.6.4.3-28977 bw=2MHz channels=9080,9160,9240 key=WPA-PSK power=6 mcs=255\n"
        for role in roles
    )
    associated = "pair connected freq=9080\n"
    usb = read("outage-usb")
    match = re.fullmatch(
        re.escape(boot + profile + associated +
                  "traffic begin lead_seconds=4\nwithdrawing AP\npair disconnected\noffline begin seconds=8\n" +
                  boot + "pair disconnected\n") +
        r"offline end us=([1-9][0-9]*)\n" + re.escape(associated + profile + boot + "pair idle\n"), usb)
    require(match and int(match[1]) >= 8_000_000, "Missing hold or radio recovery")
    events = [row.split(maxsplit=1) for row in read("outage-events").splitlines()]
    messages = [row for row in usb.splitlines() if not row.startswith(("ap ", "sta "))]
    require([event for _, event in events] == messages + ["probe finished status=0", "control finished status=0"],
            "Incomplete or different coordinator events")
    times = [float(stamp) for stamp, _ in events]
    require(times == sorted(times) and times[0] >= 0 and times[2] - times[1] >= 4 and times[6] - times[4] >= 8,
            "Invalid coordinator timeline")
    print(f"radio_hold_us={match[1]} rejoined=908MHz")


def main():
    expected = "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                       for path in sorted(ARCHIVE.glob("*.txt")))
    require((ARCHIVE / "SHA256SUMS").read_text() == expected, "Archive changed")
    for case in ("clean", "loss", "outage"):
        trace = read(case)
        require(trace.startswith(f"RESUME case={case} network=ethernet\n"), "Expected bridge capture")
        print(case, check(trace, case))
    control()


if __name__ == "__main__":
    main()
