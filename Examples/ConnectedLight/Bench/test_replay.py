"""Demand the observations themselves, without relying on file digests."""
import re

import replay


def reject(name, text, change):
    try:
        replay.check(name, text)
    except ValueError:
        return
    raise AssertionError(f"{name} accepted {change}")


def test(name):
    text = replay.archived(name)
    replay.check(name, text)
    lines = text.splitlines(keepends=True)
    count = 0
    for index, line in enumerate(lines):
        for replacement in ("", line * 2):
            changed = "".join(lines[:index] + [replacement] + lines[index+1:])
            reject(name, changed, f"edit to line {index+1}")
            count += 1

    def edit(pattern, replacement):
        nonlocal count
        changed, n = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
        if n != 1 or changed == text:
            raise AssertionError(f"unused {name} mutation {pattern}")
        reject(name, changed, pattern)
        count += 1

    edit(r"^# S3 FLASH verified elf=[a-f0-9]+", "# S3 FLASH verified elf=" + "1" * 64)
    if name == "offline":
        edit("last_age_ms=502", "last_age_ms=501")
        edit("WIFI READY", "WIFI ip=<IPv4>")
        edit("READ percent=0", "READ percent=60")
        edit("session=1", "session=2")
        return count
    edit(r"^\d+ PI USB C6 SOURCE", "999999 PI USB C6 SOURCE")
    edit(r"^(\d+) PI USB C6 SOURCE", r"\1 C6 abort() was called\n\1 PI USB C6 SOURCE")
    edit(r"^(\d+) RELAY OK", r"\1 RELAY CLOSED")
    edit(r"^(\d+) (C6 WIFI source=ok)\n(\d+) (RELAY OK)", r"\1 \4\n\3 \2")
    if name in replay.OBSERVATIONS:
        label = next(iter(replay.OBSERVATIONS[name]))
        edit(rf"^(\d+) {re.escape(label)}", lambda m: f"{int(m[1]) + 1} {label}")
    if name == "sign2":
        edit(r"last_age_ms=504", "last_age_ms=505")
        edit(r"FAIL stage=readback code=40", "END PASS")
        edit(r"FAILED fatal board diagnostic", "CLOSED")
        return count
    if name == "sign1":
        edit("TAKEN ", "RENEWED ")
        edit('"last_ms":503', '"last_ms":505')
        edit("ValueError:", "PASS")
    edit(r"replies=\d+", "replies=900")
    edit(r"delay_ms=250", "delay_ms=5")
    edit(r"largest=\d+", "largest=1")
    edit(r"stack=\d+", "stack=1")
    edit(r'"http_stack":\d+', '"http_stack":1')
    edit(r'"minimum":\d+', '"minimum":1')
    edit(r'"current":1', '"current":0')
    edit(r'"on":1', '"on":0')
    if name == "sustain4":
        edit('RENEWAL_MS 12370', 'RENEWAL_MS 2900')
        edit('"expiries":6', '"expiries":0')
        edit("SET 1 12 80 APPLIED", "SET 1 11 80 APPLIED")
        edit(r"^(\d+) PI COMMAND SET 1 8", lambda m: f"{int(m[1])+1} PI COMMAND SET 1 8")
        edit("ValueError:", "PASS")
        return count
    if name == "cut1":
        edit(r'"expired_on":1', '"expired_on":0')
        edit(r'"web_cutoffs":0', '"web_cutoffs":1')
        edit(r'"last_on_us":252098', '"last_on_us":100')
        edit(r'ValueError:', 'PASS')
        return count
    edit(r"roundtrip_us=\d+", "roundtrip_us=999999999")
    edit(r"discovery_us=\d+", "discovery_us=1")
    edit(r"scan_link_us=\d+", "scan_link_us=1")
    edit(r"END PASS", "END FAIL")
    if name in ("cut", "hold"):
        edit(r'rssi=-?\d+', "rssi=-999")
        edit(r'"tick_gap_us":\d+', '"tick_gap_us":999999')
        edit(r'"edges":\d+', '"edges":1')
        edit(r'"expired_on":\d+', '"expired_on":9')
        edit(r'"web_cutoffs":\d+', '"web_cutoffs":9')
    if name == "cut":
        edit(r"LIGHT BLE reset reason=\d+", "LIGHT BLE reset reason=0")
        edit(r"GONE reason=\d+", "GONE reason=0")
        edit(r"write_to_local_disconnect_us=\d+", "write_to_local_disconnect_us=99999999")
        edit(r"DELAYED SET 2 85 320", "DELAYED SET 2 85 50")
        edit(r'"cutoffs":1', '"cutoffs":0')
        edit("123316", "5000")
        edit("143553", "143552")
        edit("248382", "0")
        edit("Host is unreachable", "unexpected failure")
        edit(r'"expired_zero":1', '"expired_zero":0')
    if name in ("hold", "sustain"):
        edit(r"USB S3 WAIT", "USB S3 LEAVE")
        edit(r"seq=256", "seq=255")
        edit(r"att=128", "att=0")
        if name == "hold":
            edit(r'"ble_gap_us":\d+', '"ble_gap_us":9999999')
            edit(r'"ble_writes":301', '"ble_writes":300')
            edit(r'"last_on_us":\d+', '"last_on_us":1')
        edit(r"PI HOLD (.*)\"on\":1", r'PI HOLD \1"on":0')
        edit(r"host_stack_left=\d+", "host_stack_left=1")
    if name == "sustain":
        edit(r"RENEWAL_MS \d+", "RENEWAL_MS 1")
        edit(r"SET 1 31 0 BUSY", "SET 1 31 0 APPLIED")
        edit(r"SET 1 31 0 APPLIED", "SET 2 31 0 APPLIED")
        edit(r'AFTER_CLOSE (.*)"on":1', r'AFTER_CLOSE \1"on":0')
        edit(r"READ percent=0 on=0 disconnects=1", "READ percent=0 on=0 disconnects=2")
    if name == "sign":
        edit(r"WS SESSION 2", "WS SESSION 1")
        edit(r"SET 1 5 100 STALE", "SET 1 5 100 APPLIED")
        edit(r"att=131", "att=0")
        edit(r"SET 1 3 30 BUSY", "SET 1 3 30 ORDER")
        edit(r"DELAYED SET 1 4 80 540", "DELAYED SET 1 4 80 100")
        edit(r'"last_ms":5\d\d', '"last_ms":499')
    return count


if __name__ == "__main__":
    for name in replay.RUNS:
        print(f"{name} rejected {test(name)} altered captures")
