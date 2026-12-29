"""Reduce verified GNSS status to eight availability bits on the USB host."""
from __future__ import annotations

from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


GNSS = Path(__file__).resolve().parents[2] / "Gnss"

# Other examples have their own replay.py. Load this specific sibling without
# putting it on sys.path or replacing the caller's replay module.
_spec = spec_from_file_location("Examples.Gnss.replay", GNSS / "replay.py")
gnss = module_from_spec(_spec)
_spec.loader.exec_module(gnss)


def _digest(manifest, filename):
    records = (line.split() for line in manifest.read_text(encoding="ascii").splitlines())
    value, = [digest for digest, path in records if path == filename]
    return value


def _window(raw, source):
    mode = "live" if source == "recovery" else source
    text = raw.decode("ascii").replace("\r\n", "\n")
    gnss.require(text.endswith("\n"), "Incomplete status capture")
    lines = text[:-1].split("\n")
    elf = _digest(GNSS / "images.sha256", f".build/{mode}/plus/esp32s3/gnss.elf")
    if mode == "gap":
        gnss.replay(lines, elf, "plus")
    else:
        # The archived live run has two genuine timeouts. It deliberately
        # fails the separate gnss.live test for uninterrupted traffic.
        gnss.check_boot(lines, elf, "plus")

    states = []
    previous = None
    carried = backlog = 0
    boundary = None
    for line in lines[1:]:
        if mode == "gap" and line in ("GNSS gap begin", "GNSS gap end"):
            boundary = line
            continue
        ms, state, received, counts, stack = gnss.sample(line)
        if previous is None:
            gnss.require(received <= 256 and stack <= 4096, "Missing first read or impossible stack")
            old_state, data, changes, elapsed = "waiting", received, counts, ms
        else:
            old_ms, old_state, old_received, old_counts, old_stack = previous
            elapsed = ms - old_ms
            gnss.require(0 < elapsed <= 1500 and (elapsed >= 1000 or state != old_state or boundary),
                         "Missing or mistimed status row")
            gnss.require(stack <= old_stack, "Stack watermark increased")
            data = received - old_received
            if boundary == "GNSS gap end":
                # The firmware flushes the parser once. UART bytes survive.
                old_state, old_counts = "waiting", (0, 0, 0, 0, 0)
                carried = 0
            changes = tuple(new - old for new, old in zip(counts, old_counts))

        reports, fixes, repeats, rejected, other = changes
        gnss.require(data >= 0 and min(changes) >= 0 and fixes <= reports, "Counter discontinuity")
        gnss.require(data or not (reports or repeats or other), "New sentences without bytes")
        gnss.require(not repeats or counts[1], "Repeat before any fix")
        # Same UART and minimum sentence bounds as gnss.live. No partial
        # sentence can survive the parser flush.
        backlog = max(0, backlog + data - elapsed)
        minimum = 26 * reports + 25 * fixes + 51 * repeats + 11 * other + rejected
        carried = min(128, carried + data - minimum)
        gnss.require(backlog <= 2048 + 256 + 128 and carried >= 0, "Implausible byte count")
        if reports:
            gnss.require(state in gnss.REPORT and (fixes if state == "fix" else reports > fixes),
                         "Latest report contradicts state")
        else:
            gnss.require(state in (old_state, "timeout"), "Changed state without a fresh report")
        previous = ms, state, received, counts, stack
        boundary = None
        states.append(state)

    # Consecutive status observations. A held but unexpired fix still counts.
    first = states.index("timeout")
    window = states[first - 3:first + 5]
    gnss.require(len(window) == 8 and all(s in gnss.REPORT for s in window[:3])
                 and window[-1] in gnss.REPORT, "Need reports before expiry and after recovery")
    gnss.require(mode != "gap" or "waiting" in window[4:], "Window missed the parser reset")
    if source == "recovery":
        # Align the first recovered fix with delivery ID 4, where the
        # receiver can commit the value and restart before acknowledging it.
        recovered = states.index("fix", first + 1)
        window = states[recovered - 3:recovered + 5]
        gnss.require(len(window) == 8 and window[2] == "timeout", "Missing the first recovery window")
    return "".join("1" if state == "fix" else "0" for state in window)


def batch(source: str) -> str:
    """Eight consecutive status bits from a hash-verified Plus transcript.

    Gap and live place the first timeout at ID 4. Recovery shifts the live
    window to put the first fresh fix after that timeout at ID 4 instead.
    """
    if source not in ("gap", "live", "recovery"):
        raise ValueError("Choose gap, live or recovery")
    filename = "sky.txt" if source == "gap" else "long-live.txt"
    results = GNSS / "results"
    raw = (results / filename).read_bytes()
    gnss.require(sha256(raw).hexdigest() == _digest(results / "SHA256SUMS", filename),
                 "Archived GNSS capture changed")
    return _window(raw, source)


def gap_batch(path: str | Path) -> str:
    """Validate a new complete Plus gap capture before extracting any status bits."""
    return _window(Path(path).read_bytes(), "gap")
