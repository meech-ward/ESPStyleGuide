"""Parse the complete response of one timer run including its pre-sleep identity."""
import re


def verify(rows, chip, elf, mode):
    if chip not in ("esp32s3", "esp32c6") or not re.fullmatch("[a-f0-9]{64}", elf):
        raise ValueError("Need chip and ELF SHA-256")
    if mode not in ("run", "reverse", "damage") or len(rows) != (5 if mode == "damage" else 12):
        raise ValueError("Wrong mode or incomplete timer transcript")
    header = f"WAKE image chip={chip} elf={elf}"
    if rows[:2] != [header, "WAKE idle"] or rows[3] != header:
        raise ValueError("Boot and resumed identities must match")
    start = re.fullmatch(f"WAKE armed {mode.upper()} ([a-f0-9]{{8}})", rows[2])
    if not start or start[1] == "00000000":
        raise ValueError("Missing run identifier")
    run = start[1]
    if mode == "damage":
        if rows[4] != f"WAKE stopped reason=invalid-record observed={run} reset=deep":
            raise ValueError("Corrupt record must stop on the next boot")
        return run, [], []
    if rows[4] != f"WAKE recovered run={run} reset=deep timer_bit=16":
        raise ValueError("Wrong run, reset or timer bit")

    light, deep = [], []
    previous = 0
    schedule = (100000, 500000, 1000000)
    if mode == "reverse":
        schedule = schedule[::-1]
    for i, target in enumerate(schedule + (500000, 1500000, 3000000)):
        name = "light" if i < 3 else "deep"
        row = re.fullmatch(rf"WAKE {name} step={1 + i % 3} request_us={target} "
                           r"elapsed_us=([1-9][0-9]*) uptime_us=([1-9][0-9]*) causes=16", rows[i + 5])
        if not row:
            raise ValueError("Missing scheduled timer wake")
        elapsed, uptime = map(int, row.groups())
        if name == "light":
            if abs(elapsed - target) > target // 10 or uptime - previous < elapsed:
                raise ValueError("Light sleep timing or timebase mismatch")
            previous = uptime
            light.append(elapsed)
        else:
            if not target * 9 // 10 <= elapsed <= target + 500000 or uptime >= min(previous, 500000):
                raise ValueError("Deep sleep timing or timebase mismatch")
            deep.append(elapsed)
    end = re.fullmatch(r"WAKE end stack=([1-9][0-9]{0,3})", rows[11])
    if not end or int(end[1]) > 4096:
        raise ValueError("Missing or impossible stack observation")
    return run, light, deep
