"""Reject changes to the failure observations and the durable-but-pending reading."""
import replay


def reject(files, name, text, check=replay.check):
    assert text != files[name]
    try:
        check({**files, name: text})
    except (ValueError, RuntimeError):
        return
    raise AssertionError(f"Accepted a changed {name} capture")


if __name__ == "__main__":
    files = replay.load()
    replay.verify(files)
    edits = 0
    for name, text in files.items():
        lines = text.splitlines(keepends=True)
        for index, row in enumerate(lines):
            for count in (0, 2):
                reject(files, name, "".join(lines[:index] + [row] * count + lines[index+1:]))
                edits += 1
    changes = (
        ("relay", "-0x2700", "-0x0001"),
        ("relay", "7298 C6 WIFI", "7198 C6 WIFI"),
        ("relay", replay.SENDER, replay.PANEL),
        ("peer", "TLS unexpected_failure", "PUT seq=1 ppm=1053 effect=new status=200 bytes=6 delay_s=0"),
        ("receiver", "skipped=4", "skipped=3"),
        ("receiver", "failed=0 stale=1", "failed=1 stale=0"),
        ("receiver", "pending=3", "pending=2"),
        ("receiver", "'pending': '3'", "'pending': '2'"),
        ("receiver", "generation=3", "generation=2"),
        ("receiver", "'boot': '" + replay.BOOT, "'boot': '0000000000000000"),
        ("receiver", "stored=5", "stored=6"),
        ("receiver", "age_ms=23370", "age_ms=20000"),
        ("history", "1 5 3 5", "1 5 2 5"),
        ("history", "3 1064", "3 1065"),  # Committed head differs from FIFO.
        ("history", "1 1053", "1 1054"),  # Acknowledged row differs from the final DB.
        ("recovered", "1 5 5 5", "1 5 6 5"),
        ("recovered", "4 1065", "4 1064"),
        ("sense", "notifications=5", "notifications=4"),
        ("sense", "age_ms=12108", "age_ms=108"),
        ("panel", "OFFLINE seq=0", "OFFLINE seq=1"),
        ("panel", "OFFLINE seq=0 age_s=0", "OFFLINE seq=0 age_s=1"),
        ("panel", "STALE seq=5 age_s=12", "STALE seq=5 age_s=11"),
    )
    for name, old, new in changes:
        reject(files, name, files[name].replace(old, new, 1))
    reject(files, "receiver", files["receiver"].replace("heap=233092", "heap=233093"), replay.verify)
    print(f"Mismatch replay rejected {edits} line edits, {len(changes)} changed observations and a heap edit.")
