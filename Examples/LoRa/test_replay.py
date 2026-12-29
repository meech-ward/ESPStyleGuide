import unittest

from replay import verify


ELF = "ab" * 32
ROWS = [
    f"WIO begin chip=esp32c6 carrier=header reset=2 busy=21 cs=22 elf={ELF}",
    "WIO step=standby-rc rx=aaaa00 result=ok",
    "WIO step=standby-status rx=a22200 result=ok",
    "WIO step=set-gfsk rx=ffff00 result=ok",
    "WIO step=check-gfsk rx=002400 result=ok",
    "WIO step=set-lora rx=ffff00 result=ok",
    "WIO step=check-lora rx=002401 result=ok",
    "WIO ready mode=standby-rc type=lora",
]


class Replay(unittest.TestCase):
    def test_good(self):
        verify(ROWS, "c6-header", ELF)
        kit = ROWS.copy()
        kit[0] = f"WIO begin chip=esp32s3 carrier=b2b reset=42 busy=40 cs=41 elf={ELF}"
        for profile in ("s3-b2b", "plus-b2b"):
            verify(kit, profile, ELF)
        with self.assertRaises(ValueError):
            verify(kit, "c6-header", ELF)

    def test_identity(self):
        with self.assertRaises(ValueError):
            verify(ROWS, "s3-b2b", ELF)
        with self.assertRaises(ValueError):
            verify(ROWS, "c6-header", "10" * 32)

    def test_unreliable_capture(self):
        for i in range(len(ROWS)):
            with self.assertRaises(ValueError):
                verify(ROWS[:i] + ROWS[i + 1:], "c6-header", ELF)
            with self.assertRaises(ValueError):
                verify(ROWS[:i + 1] + ROWS, "c6-header", ELF)

    def test_progression(self):
        for index, line in (
            (3, ROWS[5]),
            (4, ROWS[4].replace("002400", "002401")),
            (6, "WIO failed step=check-lora operation=result error=263"),
            (7, "WIO ready mode=standby-rc type=gfsk"),
        ):
            broken = ROWS.copy()
            broken[index] = line
            with self.assertRaises(ValueError):
                verify(broken, "c6-header", ELF)

    def test_reset_failure_after_standby(self):
        broken = ROWS.copy()
        broken[2] = "WIO step=standby-status rx=aa2a00 result=ok"
        with self.assertRaises(ValueError):
            verify(broken, "c6-header", ELF)

    def test_untrusted_verdict(self):
        for value in ("002400", "002601", "002801", "002a01", "003401", "ffffff"):
            broken = ROWS.copy()
            broken[6] = broken[6].replace("002401", value)
            with self.assertRaises(ValueError):
                verify(broken, "c6-header", ELF)


if __name__ == "__main__":
    unittest.main()
