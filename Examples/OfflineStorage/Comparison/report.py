"""Verify the two USB runs per storage backend and compare their measured costs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

RESULTS = Path(__file__).resolve().parent / "results"
CAPACITY = {"ram": 128, "littlefs": 3840, "flash": 3969}
# sizeof(store) in the three C6 builds. Check the ELF's store symbol if the ABI changes.
OBJECT_BYTES = {"ram": 5128, "littlefs": 1040, "flash": 48}
DIRAM = 512 * 1024
RTC_RAM = 16 * 1024
TICK_US = 10_000  # 100 Hz on this target
RECORD = 48
FLASH_BYTES_PER_US = 10  # 40 MHz DIO, even ignoring command and address cycles
CHECKSUM = {
    "images.json": "30ce738102b2566234ede0c1c797a4a7d74eef3a648f83e6fad1e6f4b0c3b130",
    "ram.txt": "c79707d1b97307393f72636e9705268d0c8a736186fbf261f0a29c4fc776c1b5",
    "littlefs.txt": "5e30a38ae07ac219eb800d32175d665fb87c15bfa182eed2bb8d5fc0a6b4f931",
    "flash.txt": "4358aabd3d68ee6743d8e5552b87a2af2705e1927c4512b173d826649e25d658",
}
RETEST = RESULTS.parent / "retest"
UPDATED = {
    "images.json": "6ab8838c07c1be6b9606fc0e45539273c866cd81b7b42cb4b62b2ecd737e72f4",
    "ram.txt": "d18bb3323a5cdca613f5c28c96e48f091d60c50658b9a2eb745a86bd1cdf327d",
    "littlefs.txt": "5c673eda09fb22a774142bfd21a69ba402585f12c2b89f0612b49bb473123973",
    "flash.txt": "692af1a9da9635bd0feaec9e4f27ee81806596c466a339ecec08ca772354df35",
}
PHASE = "depth writes sum_us max_us acks ack_us ack_max wall_us task_us bytes erases stack heap"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def check_images(images):
    require(isinstance(images, dict) and images.keys() == CAPACITY.keys(), "expected all three builds")
    identities, apps = set(), set()
    for name, image in images.items():
        require(digest(image["elf"]), f"{name} invalid ELF digest")
        identities.add(image["elf"])
        parts = image["images"]
        require(set(parts) == {"0x0", "0x8000", "0x10000"}, f"{name} unexpected image layout")
        for size, checksum in parts.values():
            require(type(size) is int and size > 0 and digest(checksum), f"{name} invalid flash part")
        require(parts["0x0"] == images["ram"]["images"]["0x0"] and
                parts["0x8000"] == images["ram"]["images"]["0x8000"], "bootloader or partition table changed")
        size, app = parts["0x10000"]
        require(size == image["app_bytes"] and size <= 0x300000, f"{name} incorrect application size")
        apps.add(app)
    require(len(identities) == len(apps) == 3, "expected three distinct firmware images")


def parse(line, prefix, fields):
    names = fields.split()
    pattern = prefix + "".join(f" {key}=([0-9]+)" for key in names)
    match = re.fullmatch(pattern, line)
    require(match, f"expected {prefix} with fields {fields}")
    return dict(zip(names, map(int, match.groups())))


def phase(line, label, depth, writes, acks, persistent):
    data = parse(line, "PHASE " + label, PHASE)
    require((data["depth"], data["writes"], data["acks"]) == (depth, writes, acks),
            f"{label} incorrect queue workload")
    for count, total, peak in ((writes, data["sum_us"], data["max_us"]),
                               (acks, data["ack_us"], data["ack_max"])):
        # A persistent operation reads or programs flash. Allow RAM operations
        # to round down to zero, but require time for the other flash operations.
        minimum = peak + (count - 1 if count and persistent else 0)
        require(minimum <= total <= peak * count and peak < 2**32 and (not count or total),
                f"{label} inconsistent timings")
    require(data["sum_us"] + data["ack_us"] <= data["wall_us"] and data["wall_us"] > 0,
            f"{label} invalid wall time")
    # task_us brackets a scheduling delay outside the wall timer, including for an empty drain.
    require(0 < data["task_us"] < 2**32 and data["task_us"] <= data["wall_us"] + 2 * TICK_US,
            f"{label} inconsistent task time")
    require(0 < data["stack"] <= 8192 and data["heap"], f"{label} missing task metrics")
    # The only writes are inside the timed successful calls. Give each
    # integer duration up to one extra microsecond for timer quantization.
    transfer_us = data["sum_us"] + data["ack_us"] + writes + acks
    require(data["bytes"] <= transfer_us * FLASH_BYTES_PER_US, f"{label} impossible flash traffic")
    return data


def check_filesystem(data):
    # Both write phases start empty and reach at least 96 records before
    # releasing any. No 80-record file is removed while it can still grow.
    # Closing each append above the inline limit copies the growing partial
    # block to a newly erased sector. Count only a single record while inline.
    sizes = [RECORD * (i % 80 + 1) for i in range(data["writes"])]
    minimum = sum(size if size > 256 else RECORD for size in sizes)
    require(data["bytes"] >= minimum + 16 * data["acks"], "missing filesystem writes")
    require(data["erases"] >= sum(size > 256 for size in sizes), "missing filesystem erases")


def verify(name, image, text):
    rows = text.splitlines()
    require(len(rows) == 9 and rows[4] == rows[8] == "END PASS", f"{name} incomplete runs")
    header = re.fullmatch(rf"BENCH store={name} object=([0-9]+) sample=40 elf=([a-f0-9]{{64}})", rows[0])
    require(header and header[2] == image["elf"] and rows[0] == rows[5], f"{name} inconsistent firmware")
    obj = int(header[1])
    static = image["static_diram"]
    require(type(static) is int and obj == OBJECT_BYTES[name] and obj <= static <= DIRAM, "invalid object size")

    limit = CAPACITY[name]
    recovered = 0 if name == "ram" else limit
    start, resume = [parse(rows[i], "OPEN", "capacity depth us bytes erases") for i in (1, 6)]
    require(start["capacity"] == resume["capacity"] == limit and start["depth"] == 0 and
            resume["depth"] == recovered, f"{name} wrong restart state")
    persistent = name != "ram"
    if persistent:
        # First open checks the entire erased partition. Reopening reads
        # at least the payload of every recovered record.
        require(start["us"] * FLASH_BYTES_PER_US >= 256 * 1024 and
                resume["us"] * FLASH_BYTES_PER_US >= recovered * RECORD, f"{name} impossible scan time")
    steady = phase(rows[2], "steady", 0, 512, 512, persistent)
    full = phase(rows[3], "full", limit, limit + 1, 1, persistent)
    drain = phase(rows[7], "drain", 0, 0, recovered, persistent)
    require(static + max(p["heap"] for p in (steady, full, drain)) <= DIRAM + RTC_RAM,
            "reported heap and static allocation exceed internal RAM")
    require(full["stack"] <= steady["stack"] and full["heap"] <= steady["heap"], "low point increased")
    costs = [(p["bytes"], p["erases"]) for p in (start, steady, full, resume, drain)]
    if name == "ram":
        require(all(c == (0, 0) for c in costs), "RAM used flash")
    elif name == "flash":
        # 52 bytes per append, 8 per release and 24 per sector rotation after the first.
        # Only the original firmware erased the first sector at startup.
        original = image["elf"] == "d364ff8534e9ae1d3b64f757e85474a71a0e17b83f94dea3e2864590bfed6b48"
        require(costs == [(12, int(original)), (512 * 60 + 8 * 24, 8), ((limit + 1) * 52 + 8 + 63 * 24, 63),
                          (0, 0), (limit * 8, 0)], "unexpected ring write or erase count")
    else:
        require(costs[3] == (0, 0), "unexpected writes reopening filesystem")
        for programmed, erases in (costs[0], costs[1], costs[2], costs[4]):
            require(programmed and programmed % 16 == 0 and erases, "unexpected filesystem activity")
        for data in (steady, full, drain):
            check_filesystem(data)

    return dict(app_bytes=image["app_bytes"], static_diram=image["static_diram"], object_bytes=obj,
                restored=recovered, capacity=limit, start=start, steady=steady, full=full, resume=resume,
                drain=drain, mean_append_us=steady["sum_us"] / 512, mean_ack_us=steady["ack_us"] / 512,
                programmed_per_sample=steady["bytes"] / 512,
                min_stack=min(steady["stack"], full["stack"], drain["stack"]),
                worst_append_us=max(steady["max_us"], full["max_us"]),
                worst_ack_us=max(steady["ack_max"], full["ack_max"], drain["ack_max"]))


def compare(folder=RESULTS, *, recorded=False):
    inputs = {filename: (folder / filename).read_bytes() for filename in CHECKSUM}
    images = json.loads(inputs["images.json"])
    check_images(images)
    summary = {name: verify(name, image, inputs[name + ".txt"].decode()) for name, image in images.items()}
    # Match one complete set. A copied RAM capture from another trial
    # can have the same image and plausible counters but different timings.
    pinned = {RESULTS: CHECKSUM, RETEST: UPDATED}.get(folder.resolve())
    if pinned or recorded:
        expected = pinned or (UPDATED if sha256(inputs["images.json"]).hexdigest() == UPDATED["images.json"]
                              else CHECKSUM)
        for filename, contents in inputs.items():
            require(sha256(contents).hexdigest() == expected[filename], f"recorded {filename} changed")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=RESULTS,
                        help="directory with images.json and the three paired captures")
    parser.add_argument("--json", action="store_true", help="include detailed phase counters")
    parser.add_argument("--recorded", action="store_true", help="require the recorded file digests even for a copy")
    args = parser.parse_args()
    try:
        summary = compare(args.folder, recorded=args.recorded)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"Cannot verify comparison. {exc}")
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        for name, row in summary.items():
            print(f"{name} restored {row['restored']}/{row['capacity']}, open {row['resume']['us']} us, "
                  f"steady mean append {row['mean_append_us']:.2f} us, ACK {row['mean_ack_us']:.2f} us, "
                  f"{row['programmed_per_sample']:.2f} bytes per reading, {row['steady']['erases']} erases")
