"""Check the physical guide capture. The C++ host check supplies intermediate gesture samples."""
from pathlib import Path
import re

ELF = "ce9106f0ecd2c02facee1d85625eae256711afec30a78ae69a8f337782492f84"
TARGETS = [(120, 120), (120, 42), (198, 120), (120, 198), (42, 120)]
EVENT = re.compile(r"TOUCH event=(\d+) ms=(\d+) from=(\d) to=(\d) x=(\d+) y=(\d+) retry=([01]) mask=([0-9a-f]{2})")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(text):
    lines = iter(text.splitlines())
    require(next(lines, "") == "FLASH verified elf=" + ELF, "Firmware mismatch")
    state = contacts = misses = last = 0
    expected_mask = "ff"
    hits = bytearray(10)
    prior = (0, 0, 0)
    gesture = pending = None
    done = None
    followup = []
    for line in lines:
        event = EVENT.fullmatch(line)
        if event:
            number, stamp, before, after, x, y, retry = map(int, event.groups()[:7])
            require(not pending and last < stamp and before == state < 8, "Out of order")
            require(after in (before, before + 1) and 0 <= x < 240 and 0 <= y < 240, line)
            if number == contacts + 1:
                contacts = number
                gesture = stamp, x, y
            else:
                require(number == contacts and before in (5, 6) and gesture is not None, line)
            if state < 5:
                tx, ty = TARGETS[state]
                hit = (x - tx)**2 + (y - ty)**2 <= 28**2
                require(hit == (after > state) and hit != bool(retry), "Incorrect tap decision")
                if hit:
                    hits[2*state:2*state+2] = bytes([x, y])
                    expected_mask = ("ff", "05", "01", "01", "01")[state]
            elif after > state:
                require(not retry and gesture, line)
                start, x0, y0 = gesture
                if state == 5:
                    require(stamp - start >= 800 and (x-120)**2 + (y-120)**2 <= 28**2, "Short hold")
                elif state == 6:
                    require((x0-52)**2 + (y0-124)**2 <= 28**2 and x >= 177 and 88 <= y <= 160,
                            "Wrong slide endpoints")
                else:
                    require(37 <= x < 115 and 147 <= y < 198, "Expected the YES button")
            require(event[8] == expected_mask, "Wrong axis candidates")
            misses += retry
            state = after
            pending = stamp, x, y
            continue
        require(line.startswith("TOUCH step="), line)
        columns = line.split()[1:]
        d = dict(pair.split("=", 1) for pair in columns)
        require(len(columns) == len(d) and d["elf"] == ELF, "Mixed firmware or duplicate fields")
        stamp = int(d["ms"])
        require(stamp > last and int(d["step"]) == state and d["mask"] == expected_mask, line)
        last = stamp
        require(int(d["contacts"]) == contacts and int(d["misses"]) == misses and
                d["hits"] == hits.hex(), "Contact totals do not match")
        if done is not None:
            # Two later USB attachments found the same completed session.
            require(int(d["invalid"]) == 1 and d["low"] == "0" and d["raw"] == "00404a0001",
                    "Unexpected idle touch state")
            followup.append(stamp)
        else:
            require(d["invalid"] == "0", "Invalid report before the final gesture")
        require(d["probe"] == "ESP_ERR_NOT_FOUND" and d["rtc"] == d["last"] == "ESP_OK" and
                d["errors"] == "0" and min(int(d["stack"]), int(d["draw_us"])) > 0, line)
        counts = tuple(int(d[k]) for k in ("edges", "reads", "points"))
        require(all(b >= a for a, b in zip(prior, counts)) and counts[1] >= counts[2] >= contacts, line)
        if pending:
            raw = bytes.fromhex(d["raw"])
            require(len(raw) == 5 and raw[0] == 1 and pending == (stamp, raw[2], raw[4]) and
                    counts[2] > prior[2], "Raw touch mismatch")
            pending = None
        require(int(d["rgb"]) == (1 if state == 8 else -1), "Incorrect color result")
        if state == 8 and done is None:
            done = counts
        prior = counts
    require(not pending and state == 8 and (contacts, misses) == (10, 2) and
            done == (322, 251, 242), "Incomplete guided run")
    require(prior == (329, 256, 245) and followup == [150123, 157623], "Missing post-run observations")
    return list(zip(hits[::2], hits[1::2]))


if __name__ == "__main__":
    text = Path(__file__).with_name("results-touch.txt").read_text()
    print("Physical touch replay passed. Accepted targets", verify(text))
    for old, new in [("to=1 x=", "to=2 x="), ("x=123 y=116", "x=193 y=116"),
                     ("raw=01007b0074", "raw=01007c0074"), ("mask=05", "mask=ff"),
                     ("ms=34214", "ms=34199"), ("x=177 y=125", "x=153 y=125"),
                     ("rgb=1", "rgb=0"), ("errors=0", "errors=1"), ("points=242", "points=230"),
                     ("invalid=1", "invalid=0")]:
        try:
            verify(text.replace(old, new, 1))
        except ValueError:
            continue
        raise SystemExit(f"Damaged trace accepted after changing {old}")
