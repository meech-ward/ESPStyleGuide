"""Host checks for eight status observations. No USB, RF or coordinates."""

from pathlib import Path
import re
import unittest
from unittest.mock import patch

from source import batch, gap_batch, GNSS


RESULTS = GNSS / "results"
SKY = RESULTS / "sky.txt"


class Source(unittest.TestCase):
    def test_consecutive_windows(self):
        # Gap rows at 4237–10187 ms include timeout twice, then waiting.
        # Live rows at 155907–161697 ms include timeout twice, then a fix.
        self.assertEqual(batch("gap"), "11100011")
        self.assertEqual(batch("live"), "11100111")
        self.assertEqual(gap_batch(SKY), batch("gap"))
        for name in ("gap2.txt", "gap3.txt", "gap4.txt"):
            self.assertEqual(gap_batch(RESULTS / name), "00000000")

    def test_recovery_row_is_id_four(self):
        rows = (RESULTS / "long-live.txt").read_text(encoding="ascii").splitlines()[1:]
        first = next(i for i, row in enumerate(rows) if " state=timeout " in row)
        window = rows[first - 1:first + 7]
        self.assertEqual([int(row.split()[1][3:]) for row in window],
                         [157907, 158307, 159317, 159677, 160677, 161697, 162727, 163727])
        self.assertIn("fixes=142 repeats=1", window[2])
        self.assertIn("fixes=143 repeats=1", window[3])
        bits = batch("recovery")
        self.assertEqual(bits, "10011111")
        self.assertEqual(bits, "".join("1" if " state=fix " in row else "0" for row in window))
        self.assertEqual(bits[:6], batch("live")[2:])

    def test_archive_integrity(self):
        for invalid in ("", "sky.txt", "long-live.txt", "../gap"):
            with self.assertRaises(ValueError):
                batch(invalid)
        for source, name in (("gap", "sky.txt"), ("live", "long-live.txt"), ("recovery", "long-live.txt")):
            # A change beyond the window still invalidates the whole source.
            changed = (RESULTS / name).read_bytes().replace(b"ms=47 ", b"ms=46 ").replace(b"ms=48 ", b"ms=46 ")
            with patch.object(Path, "read_bytes", return_value=changed):
                with self.assertRaisesRegex(ValueError, "Archived GNSS capture changed"):
                    batch(source)

    def test_new_gap_is_derived(self):
        # Keep the initial fixes but simulate recovery without satellite lock.
        data = SKY.read_bytes()
        start = data.index(b"GNSS gap end")
        for state in (b"no_fix", b"estimated"):
            after = data[start:].replace(b"state=fix", b"state=" + state)
            after = re.sub(rb"fixes=[0-9]+", b"fixes=0", after)
            with patch.object(Path, "read_bytes", return_value=data[:start] + after):
                self.assertEqual(gap_batch("new.txt"), "11100000")

    def test_unexpected_source(self):
        for name in ("live1.txt", "long-live.txt"):
            with self.assertRaises(ValueError):
                gap_batch(RESULTS / name)

    def test_invalid_fresh_rows(self):
        data = SKY.read_bytes()
        for old, new in [
            (b"rx=44", b"rx=17"),
            (b"elf=6", b"elf=8"),
            (b"baud=9600", b"baud=4800"),
            (b"errors=0", b"errors=1"),
            (b"GNSS gap begin", b"GNSS gap end"),
            (b"ms=7187 state=timeout", b"ms=7187 state=fix"),
            (b"ms=8757 state=waiting", b"ms=8757 state=fix"),
            (b"ms=10187", b"ms=9917"),
            (b"bytes=6200", b"bytes=5592"),
            (b"bytes=13536", b"bytes=90000"),
            (b"stack=2888", b"stack=2700"),
            (b"reports=14 fixes=14", b"reports=14 fixes=13"),
            (b"other=143", b"other=1234"),
            (b"ms=22247", b"ms=1"),
        ]:
            with self.subTest(edit=old):
                self.assertIn(old, data)
                with patch.object(Path, "read_bytes", return_value=data.replace(old, new, 1)):
                    with self.assertRaises(ValueError):
                        gap_batch("new.txt")

    def test_incomplete_or_extra_rows(self):
        data = SKY.read_bytes()
        rows = data.splitlines(keepends=True)
        for damaged in (data[:-1], b"preamble\n" + data, data + b"extra\n", data + data,
                        b"".join(rows[:5] + rows[6:]), b"".join(rows[:-10])):
            with patch.object(Path, "read_bytes", return_value=damaged):
                with self.assertRaises(ValueError):
                    gap_batch("new.txt")


if __name__ == "__main__":
    unittest.main()
