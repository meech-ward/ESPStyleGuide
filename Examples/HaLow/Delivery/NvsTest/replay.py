"""Check the recorded IDF Linux emulator sweep without the SDK or hardware."""
from pathlib import Path


def sweep(phase, success):
    for cut in range(success + 1):
        status = 0x6001  # ESP_ERR_FLASH_OP_FAIL
        recovered = "missing" if phase == "seed" else "previous"
        if phase == "single" and cut == 27:
            recovered = "missing"
        if cut >= 36:
            recovered = "next"
        if cut > 36:
            status = 0x1108  # ESP_ERR_NVS_REMOVE_FAILED
        if cut == success:
            status = 0
        yield f"STORE {phase} cut={cut} code={status} boot={recovered}"


def expected():
    yield from sweep("single", 39)
    yield "STORE reject=missing code=4354"
    yield "STORE overwrite bytes=152 erases=0"
    yield "STORE deleted_newest restored=older"
    for reason, code in (("short", 260), ("long", 4364), ("version", 266), ("payload", 265),
                         ("checksum", 265), ("zero", 259), ("parity", 259), ("gap", 259),
                         ("type", 4355)):
        yield f"STORE reject={reason} code={code}"
    yield from sweep("seed", 37)
    yield from sweep("second", 37)
    yield from sweep("overwrite", 39)
    yield "STORE rotate revisions=512 reopens=16 bytes=78432 erases=12"


if __name__ == "__main__":
    actual = Path(__file__).with_name("observations.txt").read_bytes()
    if actual != "".join(f"{row}\n" for row in expected()).encode("ascii"):
        raise SystemExit("Unexpected NVS observations. Run NvsTest/check.sh and inspect the diff.")
    print("NVS replay OK, 156 write boundaries, 512 healthy saves and storage controls")
