"""Synthetic rows exercise the checker only. These are not device observations."""

from replay import live, replay


def row(ms, state, reports, fixes=0):
    return (f"GNSS ms={ms} state={state} bytes={ms // 2} errors=0 reports={reports} "
            f"fixes={fixes} repeats=0 rejected=0 other=0 stack=1000")


elf = "a" * 64
lines = [
    f"GNSS ready rx=17 baud=9600 elf={elf}",
    row(100, "waiting", 0),
    *[row(1000 * n, "no_fix", n) for n in range(1, 6)],
    "GNSS gap begin",
    *[row(5100 + n * 1000, "no_fix" if n < 3 else "timeout", 5) for n in range(5)],
    "GNSS gap end",
    row(9600, "waiting", 0),
    *[row(9600 + n * 1000, "no_fix", n) for n in range(1, 6)],
]
if replay(lines, elf) != (3000, 0):
    raise RuntimeError("Expected a successful run without satellite lock")

with_fixes = lines[:-5] + [row(9600 + n * 1000, "fix", n, n) for n in range(1, 6)]
if replay(with_fixes, elf) != (3000, 5):
    raise RuntimeError("Expected five satellite fixes following the gap")

edits = [
    ("elf=a", "elf=b"), ("errors=0", "errors=1"), ("GNSS gap end", "GNSS gap begin"),
    ("ms=8100", "ms=7000"), ("state=timeout", "state=no_fix"), ("ms=9600", "ms=9550"),
    ("ms=6100 state=no_fix bytes=3050 errors=0 reports=5",
     "ms=6100 state=no_fix bytes=3050 errors=0 reports=6"),
    ("ms=9600 state=waiting", "ms=9600 state=fix"), ("ms=14600 state=no_fix", "ms=14600 state=timeout"),
    ("ms=11600", "ms=16"), ("state=no_fix", "state=fix"), ("stack=1000", "stack=0"),
]
for profile, pin, wrong_pin in (("c6", 17, 44), ("sense", 44, 17), ("plus", 44, 17)):
    boot = f"GNSS ready rx={pin} baud=9600 elf={elf}"
    capture = [boot, *lines[1:]]
    if replay(capture, elf, profile) != (3000, 0):
        raise RuntimeError(f"Failed to replay {profile} capture")
    for old, new in edits + [(f"rx={pin}", f"rx={wrong_pin}")]:
        damaged = "\n".join(capture).replace(old, new, 1).splitlines()
        try:
            replay(damaged, elf, profile)
        except ValueError:
            continue
        raise RuntimeError(f"Accepted an invalid {profile} log after changing {old}")
print("GNSS gap replay passed for C6, S3 Sense and S3 Plus, including mismatched RX pins.")


def reject(check, capture, profile="c6", **options):
    try:
        check(capture, elf, profile, **options)
    except ValueError:
        return
    raise RuntimeError("Accepted a contradictory capture")


# A receiver indoors can produce perfectly fresh reports without a fix.
continuous = lines[:2] + [row(n * 1000, "no_fix", n) for n in range(1, 32)]
indoor = live(continuous, elf)
if (indoor["duration_ms"], indoor["state"], indoor["fixes"], indoor["first_fix_row_ms"]) != (
        30000, "no_fix", 0, None):
    raise RuntimeError("Live traffic requires no satellite lock")

# Two visible acquisitions separated by a loss. Repeated status rows can
# legitimately show the same report. The next row may account for two.
s3 = [continuous[0].replace("rx=17", "rx=44"), continuous[1]]
fixes = 0
for n in range(1, 182):
    state = "no_fix" if n < 5 else "estimated" if 9 <= n < 12 else "fix"
    fixes += state == "fix"
    held = n == 16
    s3.append(row(n * 1000, state, n - held, fixes - held))
for profile in ("sense", "plus"):
    summary = live(s3, elf, profile, min_seconds=180)
    if (summary["acquisitions"], summary["losses"], summary["first_fix_row_ms"],
            summary["last_fix_row_ms"], summary["state"]) != (2, 1, 5000, 181000, "fix"):
        raise RuntimeError("Wrong acquisition history")
    reject(live, continuous, profile)
lost = live(s3 + [row(181400, "no_fix", 182, fixes)], elf, "plus")
if (lost["losses"], lost["state"], lost["last_fix_row_ms"]) != (2, "no_fix", 181000):
    raise RuntimeError("A revoked fix must remain historical")
reject(live, s3)
reject(live, lines)
reject(replay, continuous)
reject(live, continuous[:-1])
reject(live, continuous, min_seconds=31)
reject(live, continuous, min_seconds=0)
reject(live, continuous[:8] + continuous[9:])
reject(live, continuous[:8] + [continuous[0]] + continuous[8:])
reject(live, continuous[1:])
reject(live, continuous[:1] + [row(n * 1000, "waiting", 0) for n in range(32)])
reject(live, continuous[:1] + [row(0, "waiting", 0).replace("ms=0", f"ms={n * 1000}") for n in range(32)])
reject(live, continuous[:2] + [row(n * 1000, "no_fix", (n + 1) // 2) for n in range(1, 32)])
reject(live, continuous[:-3] + [row(n * 1000, "no_fix", 28) for n in range(29, 32)])
for old, new in [
    ("GNSS ready", "other"), ("elf=a", "elf=b"), ("baud=9600", "baud=19200"),
    ("errors=0", "errors=1"), ("stack=1000", "stack=4097"), ("stack=1000", "stack=900"),
    ("ms=2000", "ms=1900"), ("state=no_fix", "state=timeout"),
    ("bytes=50 ", "bytes=257 "), ("bytes=5000 ", "bytes=4500 "),
    ("bytes=15500 ", "bytes=25000 "), ("reports=11 ", "reports=9 "),
    ("reports=31 ", "reports=80 "), ("repeats=0", "repeats=1"),
    ("reports=31 fixes=0", "reports=31 fixes=1"),
]:
    reject(live, "\n".join(continuous).replace(old, new, 1).splitlines())
print("GNSS live replay passed indoor, acquisition, loss, recovery and invalid capture checks.")
