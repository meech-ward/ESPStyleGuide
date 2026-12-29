"""Validate the floor experiment offline. Each row is one Linux emulator observation."""

from pathlib import Path


def expected():
    yield "STORE reject=missing code=4354"
    yield "STORE overwrite bytes=192 erases=0"
    for fault in ("deleted_newest", "deleted_floor", "floor_zero", "floor_gap"):
        yield f"STORE reject={fault} code=259"
    for reason, code in (("short", 260), ("long", 4364), ("version", 266), ("payload", 265),
                         ("checksum", 265), ("zero", 259), ("parity", 259), ("gap", 259),
                         ("type", 4355)):
        yield f"STORE reject={reason} code={code}"

    # Cut 36 can make the image visible before either setter reports success.
    # Removing an old record or marker can fail independently.
    for phase, success, remove_failed in (("seed", 46, ()), ("second", 47, (46,)),
                                          ("overwrite", 49, (37, 38, 48))):
        for cut in range(success + 1):
            boot = "missing" if phase == "seed" else "previous"
            if cut >= 36:
                boot = "next"
            code = 0 if cut == success else 4360 if cut in remove_failed else 24577
            yield f"STORE {phase} cut={cut} code={code} boot={boot}"

    for phase, success in (("repair_first", 10), ("repair_update", 11)):
        for cut in range(success + 1):
            exposed = int(cut == success)
            code = 0 if exposed else 4360 if cut == 10 else 24577
            yield f"STORE {phase} cut={cut} code={code} exposed={exposed} boot=next"
    yield "STORE rotate revisions=512 reopens=16 bytes=99392 erases=16"


if __name__ == "__main__":
    actual = Path(__file__).with_name("observations.txt").read_bytes()
    if actual != "".join(f"{row}\n" for row in expected()).encode("ascii"):
        raise SystemExit("Unexpected floor observations. Run Floor/check.sh and inspect the diff.")
    print("Floor replay OK, 145 save boundaries, 23 repair boundaries and 512 healthy saves")
