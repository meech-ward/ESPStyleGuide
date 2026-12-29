"""Check the trials independently of their byte digests."""
import re

import replay
import replay_interrupt


def reject(name, inputs):
    try:
        if name == "interrupt":
            replay_interrupt.check(*inputs)
        else:
            replay.checked(name, *inputs)
    except ValueError:
        return
    raise AssertionError(f"{name} accepted a changed observation")


def test(name):
    original = replay.archived(name)
    replay.checked(name, *original)
    count = 0
    for index, text in enumerate(original):
        lines = text.splitlines(keepends=True)
        for i, line in enumerate(lines):
            for changed in ([], [line, line]):
                inputs = list(original)
                inputs[index] = "".join(lines[:i] + changed + lines[i+1:])
                reject(name, inputs)
                count += 1
    run = replay.TRIALS[name]
    other = replay.TRIALS["first" if name == "mapped" else "mapped"]

    for role, before, after in (
            ("peer", run.tag, other.tag),
            ("c6", run.elf, other.elf),
            ("peer", '"current":1,"percent":0', '"current":0,"percent":0'),
            ("peer", '"percent":60,"on":1', '"percent":60,"on":0'),
            ("peer", f'"last_ms":{run.expiry_ms}', '"last_ms":900'),
            ("peer", '"owner":"ble"', '"owner":"web"'),
            ("peer", '"cutoffs":0', '"cutoffs":1'),
            ("peer", '"http_stack":4424', '"http_stack":0'),
            ("peer", "REJOIN ", "REJOIN unexpected "),
            ("peer", " refused=", " refused=1"),
            ("c6", " replies=", " replies=3"),
            ("c6", "reason=close", "reason=read"),
            ("c6", "delay_ms=4000", "delay_ms=8000"),
            ("c6", "WS connected", "Rebooting...\nWS connected"),
            ("sense", "seq=256", "seq=0"),
            ("sense", "att=128", "att=0"),
            ("sense", "expiries=", "expiries=1"),
            ("sense", "seq=301 percent=0", "seq=301 percent=60")):
        index = replay.ROLES.index(role)
        inputs = list(original)
        if before not in inputs[index]:
            raise AssertionError(f"{name} missing input {before}")
        inputs[index] = inputs[index].replace(before, after, 1)
        reject(name, inputs)
        count += 1
    return count


def measurements(name):
    original = replay.archived(name)
    count = 0

    def change(role, pattern, replacement):
        nonlocal count
        index = replay.ROLES.index(role)
        inputs = list(original)
        inputs[index], edits = re.subn(pattern, replacement, inputs[index], count=1, flags=re.MULTILINE)
        if edits != 1 or inputs[index] == original[index]:
            raise AssertionError(f"{name} missing input {pattern}")
        reject(name, inputs)
        count += 1

    for key in ("free", "min", "largest", "app_stack_left", "host_stack_left"):
        change("sense", rf"\b{key}=\d+", f"{key}=1")
    for key in ("scan_link_us", "discovery_us", "roundtrip_us"):
        change("sense", rf"{key}=\d+", f"{key}=999999999")
    change("sense", r"seq=301 (.*)roundtrip_us=\d+", r"seq=301 \1roundtrip_us=999999999")
    change("sense", r"att=128 roundtrip_us=\d+", "att=128 roundtrip_us=999999999")
    change("sense", r"roundtrip_us=(\d+)", lambda m: f"roundtrip_us={int(m[1]) + 1}")
    change("sense", r"^CONNECTED ", "abort() was called\nCONNECTED ")
    change("c6", r"^WS connected ", "E (123) task_wdt: Task watchdog got triggered.\nWS connected ")
    change("c6", r"largest=\d+ stack=\d+\nWIFI source=ok", "largest=1 stack=1\nWIFI source=ok")
    change("c6", r"largest=\d+", "largest=1")
    if name == "interrupt":
        change("c6", "rssi=-63", "rssi=-999")
        change("sense", "roundtrip_us=73042", "roundtrip_us=999999999")
        change("sense", "host_stack_left=3344", "host_stack_left=1")
        change("peer", "elapsed_ms=205", "elapsed_ms=250")
    elif name == "mapped":
        change("sense", "roundtrip_us=58025", "roundtrip_us=999999999")
        change("peer", r'^(RESTORED .*)"http_stack":4424', r'\1"http_stack":1')
    return count


if __name__ == "__main__":
    changes = sum(test(n) for n in replay.TRIALS)
    changes += sum(measurements(n) for n in replay.HOLDS)
    print("ConnectedLight replay rejected", changes, "changed logs.")
