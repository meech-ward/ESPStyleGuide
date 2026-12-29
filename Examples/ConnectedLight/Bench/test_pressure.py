"""Recompute the measurements and reject incomplete or inconsistent pressure runs."""
import re
from pressure_replay import CAPTURES, RESULTS, STOCK, verify, require


def compare(text, elf, boot):
    result = verify(text, elf, boot)
    window = result["window"]
    observed = (result["samples"], result["replies"], result["median_us"], result["p95_us"],
                result["max_us"], result["hold"], result["c6"], window["tick_gap_us"],
                window["lit_tick_us"], window["ble_gap_us"], window["gap_at"], window["last_on_us"])
    reference = ((72, 208, 102061, 131470, 1333921, (39137, 124133, 12237154),
                  (245600, 246320, 234904, 225280, 4244, 4720), 119838, 7228, 149772, 125, 30043379)
                 if elf == STOCK else
                 (86, 411, 30384, 76957, 837495, (39137.5, 89135, 12230970),
                  (244412, 245468, 232992, 225280, 4244, 4528), 113930, 7408, 194798, 257, 30044216))
    require(observed == reference, f"measurement changed {observed}")


def test():
    count = 0
    for name, elf, boot, _ in CAPTURES:
        text = (RESULTS / name).read_text()
        compare(text, elf, boot)
        for pattern, replacement in [
            (r"^\d+ PI SAMPLE .*\n", ""),
            (r"^\d+ PI REFUSED 1 .*\n", ""),
            (r"^\d+ S3 WRITE seq=255 .*\n", ""),
            (r"^\d+ PI WINDOW .*\n", ""),
            (r"\broundtrip_us=\d+", "roundtrip_us=42177"),
            (r'"gap_at":\d+', '"gap_at":17'),
            (r'"ble_gap_us":\d+', '"ble_gap_us":235000'),
            (r'"lit_tick_us":\d+', '"lit_tick_us":9999'),
            (r'"tick_gap_us":\d+', '"tick_gap_us":124523'),
            (r'"expired_on":0', '"expired_on":1'),
            (r'PI REFUSED 2 \d+', 'PI REFUSED 2 21'),
            (r'PI COMMAND SET 1 0 STALE', 'PI COMMAND SET 1 0 APPLIED'),
            (r'^\d+ PI PASS pressure', '100 PI PASS pressure'),
        ]:
            changed = re.sub(pattern, replacement, text, count=1, flags=re.M)
            require(text != changed, f"unused edit {pattern}")
            try:
                compare(changed, elf, boot)
            except ValueError:
                count += 1
            else:
                raise AssertionError(f"accepted {name} edit {pattern}")
    print(f"Pressure measurements verified, {count} changes rejected without digests")


if __name__ == "__main__":
    test()
