"""Check the starter and USB captures. The separate Plus benchmark has its own analyzer."""
from pathlib import Path
import re
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def blocks(text, prefix, count, end):
    parts = re.split(rf"^{prefix} (\d+)\n", text, flags=re.M)
    require(len(parts) == 1 + count * 2, f"Expected {count} {prefix} records")
    for number in range(1, count + 1):
        label, record = parts[2 * number - 1: 2 * number + 1]
        require(int(label) == number, "Skipped or repeated run")
        lines = record.splitlines()
        require(lines and lines[-1] == end and lines.count(end) == 1, "Incomplete " + label)
        yield lines


def fields(lines, prefix):
    matches = [line for line in lines if line.startswith(prefix)]
    require(len(matches) == 1, "Expected a single " + prefix)
    return dict(re.findall(r"(\w+)=([^\s]+)", matches[0]))


def check_air(text, digest=None):
    if digest is not None:
        require(fields(text.splitlines(), "FLASH verified ") == {"elf": digest}, "Wrong AirStation image")
    require("Rebooting..." not in text and "Guru Meditation" not in text, "Unexpected restart")
    for lines in blocks(text, "BOOT", 5, "AIR FAIL"):
        require(not any(line.startswith("AIR sample=") for line in lines), "Invented reading")
        require(fields(lines, "AIR target=")["target"] == "esp32c6", "Wrong chip")
        error = fields(lines, "AIR step=")
        require(error == dict(step="probe", error="ESP_ERR_TIMEOUT", code="263"), "Wrong failure")


def check_sense(text):
    times, free = [], []
    for lines in blocks(text, "CHECK", 24, "END PASS"):
        require("CAMERA status=ESP_OK" in lines and "MIC status=ESP_OK" in lines, "Driver status")
        info = fields(lines, "CAMERA model=")
        require(info["model"] == "OV2640", "Wrong camera")
        camera = fields(lines, "CAMERA acquired=")
        require(camera["acquired"] == camera["returned"] == "12" and camera["invalid"] == "0",
                "Camera buffer mismatch")
        times.append(int(camera["elapsed_us"]))
        mic = fields(lines, "MIC rate_hz=")
        require(mic["rate_hz"] == mic["samples"] == "16000" and mic["timeouts"] == "0",
                "Incomplete audio")
        free.append(int(fields(lines, "MEM ")["internal_free"]))
    require(min(free) == max(free), "Unexpected change in this baseline's available heap")
    return len(times), min(times), max(times), free[0]


def check_starter(text, profile, chip, mb):
    lines = text.splitlines()
    build = fields(lines, "BUILD ")
    expected = f"{mb}MB"
    capacity = str(mb * 1024 * 1024)
    require((build["profile"], build["chip"], build["flash"]) == (profile, chip, expected),
            "Wrong starter build profile")
    require(build["header_3"] == {4: "0x20", 8: "0x30", 16: "0x40"}[mb],
            "Unexpected header byte for this DIO 40 MHz build")
    require(all(re.fullmatch(r"[0-9a-f]{64}", build[k]) for k in ("elf", "app", "bootloader")),
            "Incomplete build identity")
    require(fields(lines, "FLASH verified ")["elf"] == build["elf"], "Flashed ELF mismatch")
    require([s for s in lines if s.startswith("Detected flash size:")] ==
            [f"Detected flash size: {expected}"] * 3, "Unexpected probed capacity")

    seen = set()
    replies = [s for s in lines if s.startswith(("HELLO ", "CHECK ", "END ", "COMMANDS "))]
    require(len(replies) == 15, "Expected three complete starter boots")
    for i in range(0, len(replies), 5):
        hello, repeated, diagnostic, end, rejection = replies[i:i+5]
        require(hello == repeated and end == "END PASS" and rejection == "COMMANDS HELLO CHECK",
                "Unstable greeting, failed check or missing rejection")
        info = fields([hello], "HELLO ")
        require(info["chip"] == chip and info["flash"] == capacity and info["elf"] == build["elf"],
                "Running image or physical capacity mismatch")
        require(re.fullmatch(r"[0-9a-f]{16}", info["boot"]) and info["boot"] not in seen,
                "Expected a fresh starter boot token")
        seen.add(info["boot"])
        check = fields([diagnostic], "CHECK ")
        require(check["configured"] == capacity and check["heap_ok"] == "1", "Starter diagnostic")
        require(0 < int(check["min"]) <= int(check["free"]) and
                0 < int(check["largest"]) <= int(check["free"]) and int(check["stack_left"]) > 0,
                "Invalid memory report")
    return build


def check_profiles(root):
    profiles = {}
    for profile, chip, mb in (("c6", "esp32c6", 4), ("sense", "esp32s3", 8), ("plus", "esp32s3", 16)):
        text = (root / f"starter-{profile}.txt").read_text()
        profiles[profile] = check_starter(text, profile, chip, mb)
    # An observation about this capture, not a constraint on future S3 builds.
    sense, plus = profiles["sense"], profiles["plus"]
    require(sense["elf"] == plus["elf"] and sense["bytes"] == plus["bytes"] and
            all(sense[k] != plus[k] for k in ("header_3", "app", "bootloader")),
            "Unexpected S3 profile comparison")


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).parent / "results"
    check_profiles(root)
    check_profiles(root / "round08")
    check_air((root / "air.txt").read_text(),
              "bb2cee5488f59034214a90a0b4c932af3a232d490de66d8eef62fc29910295cc")
    check_air((root / "round08/air.txt").read_text(),
              "dc82a1d40c8eab8972de969eacd1b1dc79d45ad498d7664d47d3532d1dd7fe54")
    runs, low, high, available = check_sense((root / "sense.txt").read_text())
    print("Starter passed on 3 boards across 18 boots in two builds. The S3 ELF matched and the flash images differed.")
    print("Bare C6: 10 probe timeouts across two builds, no sample published")
    print(f"Sense: {runs * 12} frames, {runs * 16_000} samples, "
          f"12-frame batches {low}–{high} us, {available} bytes free after each run")
