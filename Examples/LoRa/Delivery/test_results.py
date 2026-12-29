"""Replay both directions of the durable LoRa trial and summarize the observed rows."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
import unittest

import replay
from source import GNSS, batch, gap_batch


HERE = Path(__file__).resolve().parent
BUILDS = {"esp32s3": "s3-b2b", "esp32c6": "c6-header"}


def digest(manifest, chip):
    target = f".build/{BUILDS[chip]}/{chip}/wio_delivery.elf"
    entries = (line.split() for line in manifest.read_text(encoding="ascii").splitlines())
    value, = [checksum for checksum, name in entries if name == target]
    return value


def check_files(root, folders):
    # Accept a fresh capture before sealing it. Once sealed, every file must match.
    manifest = root / "SHA256SUMS"
    required = {"source.txt", *folders}
    if manifest.exists():
        required.add(manifest.name)
    if {p.name for p in root.iterdir()} != required:
        raise ValueError("Missing or unexpected delivery trial or source file")
    for path in root.iterdir():
        if path.is_symlink() or not (path.is_dir() if path.name in folders else path.is_file()):
            raise ValueError(f"Unexpected entry {path.name}")
    for name in folders:
        for path in (root / name).iterdir():
            # replay.verify checks the exact transcript names for this restart mode.
            if (path.is_symlink() or not path.is_file() or
                    (path.name != "restarts.log" and path.suffix != ".txt")):
                raise ValueError(f"Unexpected entry {name}/{path.name}")
    if manifest.exists():
        expected = sorted(f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root)}"
                          for p in root.rglob("*") if p.is_file() and p != manifest)
        actual = manifest.read_text(encoding="ascii").splitlines()
        if sorted(line.replace("  ./", "  ", 1) for line in actual) != expected:
            raise ValueError("Delivery archive checksums or coverage changed")


def summarize(root, manifest):
    trials = {f"{tx[-2:]}-{mode}": (tx, rx, mode)
              for tx, rx in (("esp32s3", "esp32c6"), ("esp32c6", "esp32s3"))
              for mode in ("clean", "rx", "tx", "both")}
    check_files(root, trials)
    recovery = batch("recovery")
    sources = {"clean": gap_batch(root / "source.txt"), "rx": batch("live"),
               "tx": recovery, "both": recovery}
    elfs = {chip: digest(manifest, chip) for chip in BUILDS}
    seen = set()
    counts = Counter()
    times = {"ack": [], "missed": []}
    stacks = {chip: [] for chip in BUILDS}
    sums = {}
    for name, (tx, rx, mode) in trials.items():
        folder = root / name
        try:
            replay.verify(folder, mode, tx, elfs[tx], elfs[rx], sources[mode])
        except ValueError as error:
            raise ValueError(f"{name} failed replay: {error}") from error
        for path in folder.glob("*.txt"):
            lines = path.read_text(encoding="ascii").splitlines()
            if path.name == "first-tx.txt":
                run = lines[1].split()[4]
                if run in seen:
                    raise ValueError(f"Reused run in {name}")
                seen.add(run)
            chip = tx if path.name.endswith("-tx.txt") else rx
            for row in lines:
                event = row.split()[1]
                counts[event] += 1
                if event in times:
                    times[event].append(int(row.rsplit("=", 1)[1]))
                elif event == "end":
                    stacks[chip].append(int(row.rsplit("=", 1)[1]))
                elif event == "state" and path.name == "inspect-rx.txt":
                    sums[name] = int(row.rsplit("=", 1)[1])

    ack, missed = times["ack"], times["missed"]
    totals = " ".join(f"{event}={counts[event]}" for event in ("apply", "repeat", "ack", "missed"))
    stack = " ".join(f"{chip}={min(values)}" for chip, values in stacks.items())
    final = " ".join(f"{name}={sums[name]}" for name in trials)
    return (f"Delivery runs={len(seen)} {totals}\n"
            f"ACK ms min/median/max={min(ack)}/{median(ack):g}/{max(ack)} "
            f"miss ms={min(missed)}..{max(missed)} stack min bytes {stack}\n"
            f"Final sums {final}")


class Bench(unittest.TestCase):
    def test_no_fix_after_both_restart(self):
        bits = gap_batch(GNSS / "results" / "gap2.txt")
        self.assertEqual(bits, "00000000")
        manifest = HERE / "images.sha256"
        replay.verify(HERE / "no-fix", "both", "esp32s3",
                      digest(manifest, "esp32s3"), digest(manifest, "esp32c6"), bits)

    def test_archive(self):
        print(summarize(HERE / "results", HERE / "images.sha256"))


if __name__ == "__main__":
    unittest.main()
