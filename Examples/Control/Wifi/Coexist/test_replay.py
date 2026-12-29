"""Every mutation starts with the unmodified hardware logs."""
import re

import replay_run as run


def reject(data, key, pattern, replacement):
    text, matches = re.subn(pattern, replacement, data[key], count=1, flags=re.MULTILINE)
    if not matches or text == data[key]:
        raise AssertionError(f"Mutation did not apply to {key} {pattern}")
    try:
        run.check({**data, key: text})
    except (ValueError, RuntimeError):
        return
    raise AssertionError(f"Accepted damaged {key} {pattern}")


if __name__ == "__main__":
    data = run.load()
    run.check(data)
    cases = [
        ("normal", r"^FLASH verified elf=.*", run.PANEL),
        ("normal", r"^COMMIT seq=1 result=duplicate", "COMMIT seq=1 result=inserted"),
        ("wifi-drop", r"WIFI disconnected .*", ""),
        ("wifi-loss", r"PROBE result=timeout", "PROBE result=ready"),
        ("overflow", r"^SAMPLE (.* seq=25 )ppm=\d+", r"SAMPLE \1ppm=2222"),
        ("overflow", r"dropped=4", "dropped=0"),
        ("ble-loss", r"^SAMPLE (.* seq=28 )ppm=\d+", r"SAMPLE \1ppm=2222"),
        ("steady", r"^ACK seq=94 REMOVED\n", ""),
        ("steady", r"^INFO (.*)sample_stack=\d+", r"INFO \1sample_stack=9999"),
        ("panel", r"^DISPLAY state=OFFLINE ", "DISPLAY state=LIVE "),
        ("panel", r"^DISPLAY .* poll=66\n", ""),
        ("panel", r"^DISPLAY state=STALE seq=12 age_s=\d+ ", "DISPLAY state=STALE seq=12 age_s=2 "),
        ("panel", r"^DISPLAY .* poll=67$", lambda m: m[0] + "\nRebooting..."),
        ("ble1", r"^SUBSCRIBED attempt=1\n", ""),
        ("ble1", r"^AIR .* seq=25 .*\n", ""),
        ("ble1", r"^AIR .* seq=19 .*$", lambda m: m[0] + "\n" + m[0]),
        ("ble1", r"transport=timer (.*)age_ms=\d+", r"transport=timer \1age_ms=900"),
        ("ble2", r"transport=read ", "transport=notify "),
        ("ble2", r"boot=[0-9a-f]+", "boot=00000000"),
        ("ble2", r"seq=33 ppm=\d+", "seq=33 ppm=2222"),
        ("ble2", r"^AIR .*transport=timer .*\n", ""),
        ("stop1", r"drops=0", "drops=1"),
        ("sender-stop2", r"skipped=2", "skipped=0"),
        ("steady", r"min_heap=227680(?![\s\S]*min_heap=)", "min_heap=227679"),
        ("panel", r"rtc=ESP_OK", "rtc=ESP_ERR_NOT_FOUND"),
        ("panel", r"^DISPLAY .* poll=0\n", ""),
        ("panel", r"^DISPLAY .* poll=5\n", ""),
        ("panel", r"^DISPLAY .* poll=5$", lambda m: m[0] + "\n" + m[0]),
        ("ble2", r"age_ms=1490 ", "age_ms=1491 "),
        ("ble2", r"age_ms=49 ", "age_ms=50 "),
        ("stop2", r"stack=3552", "stack=3551"),
        ("sender-stop1", r"stack=3616", "stack=3615"),
        ("history", r"null,null,null,null", "null,null,null,[888,22222,33333,999999]"),
    ]
    for case in cases:
        reject(data, *case)
    print(f"Coexistence replay rejected {len(cases)} damaged captures.")
