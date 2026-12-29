"""Synthetic logs for the C6 AirStation USB checker."""
import unittest

from usb_replay import verify


ELF = "0123456789abcdef" * 4
FLASH = f"FLASH verified elf={ELF}\n"
TARGET = "AIR target=esp32c6 sda=22 scl=23 address=0x62\n"


def boot(n):
    lines = [f"BOOT {n}\n", TARGET]
    for i, offset in enumerate((0, 4900, 9900, 15000, 20000, 25000), 1):
        elapsed = 4700 + n * 100 + offset
        lines.append(f"AIR sample={i} elapsed_ms={elapsed} co2_ppm={600+n} "
                     f"temp_c={20+i}.25 rh_pct={50-i}.50\n")
    return "".join(lines) + "AIR PASS\n"


NORMAL = FLASH + boot(1) + boot(2) + boot(3)
PREFIX = (FLASH + "INTERRUPT after_sample=1\n" + TARGET +
          "AIR sample=1 elapsed_ms=4640 co2_ppm=705 temp_c=19.75 rh_pct=51.59\nRESET\n")


class UsbReplay(unittest.TestCase):
    def test_ranges(self):
        result = verify(NORMAL, elf=ELF)
        self.assertEqual(result["first_ms"], [4800, 4900, 5000])
        self.assertEqual(result["interval_ms"], (4900, 5100))
        self.assertEqual(result["co2_ppm"], (601, 603))
        self.assertEqual(result["temp_c"], (21.25, 26.25))
        self.assertEqual(result["rh_pct"], (44.50, 49.50))
        self.assertIsNone(result["interrupted_ms"])
        self.assertEqual(verify("Detected flash size: 4MB\nHard resetting via RTS pin...\n" +
                                NORMAL.replace("\n", "\r\n")), result)

    def test_boot_count_and_identity(self):
        for text in ("", NORMAL + boot(4), FLASH + boot(1) + boot(2), NORMAL + "Rebooting...\n",
                     NORMAL + "AIR PASS\n", FLASH + NORMAL, NORMAL.replace(ELF, ELF[:-1])):
            with self.subTest(text=text), self.assertRaises(ValueError):
                verify(text)
        with self.assertRaises(ValueError):
            verify(NORMAL, elf="a" * 64)
        with self.assertRaises(ValueError):
            verify(FLASH, boots=0)

    def test_missing_or_duplicate_line(self):
        lines = NORMAL.splitlines(keepends=True)
        for index, line in enumerate(lines):
            for copies in (0, 2):
                damaged = lines[:index] + [line] * copies + lines[index+1:]
                with self.subTest(index=index, copies=copies), self.assertRaises(ValueError):
                    verify("".join(damaged))

    def test_damaged_run(self):
        for old, new in [
            ("BOOT 2", "BOOT 1"), ("BOOT 1", "BOOT 2"), ("esp32c6", "esp32s3"),
            ("sda=22", "sda=5"), ("scl=23", "scl=22"), ("0x62", "0x63"),
            ("sample=3", "sample=2"), ("sample=6", "sample=7"),
            ("AIR sample=2", "Rebooting...\nAIR sample=2"),
            ("AIR sample=3", "Guru Meditation Error\nAIR sample=3"),
            ("AIR sample=4", "AIR step=read error=ESP_ERR_TIMEOUT code=263\nAIR sample=4"),
            ("AIR PASS", "AIR FAIL"), ("AIR PASS", "AIR FAIL\nAIR PASS"),
            ("elapsed_ms=4800", "elapsed_ms=900"), ("elapsed_ms=9700", "elapsed_ms=4800"),
            ("elapsed_ms=9700", "elapsed_ms=14700"), ("elapsed_ms=29800", "elapsed_ms=36700"),
            ("co2_ppm=601", "co2_ppm=0"), ("co2_ppm=601", "co2_ppm=65535"),
            ("temp_c=21.25", "temp_c=NaN"), ("temp_c=21.25", "temp_c=99.75"),
            ("rh_pct=49.50", "rh_pct=100.01"), ("rh_pct=49.50", "rh_pct=-1.00"),
        ]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, NORMAL)
                with self.assertRaises(ValueError):
                    verify(NORMAL.replace(old, new, 1))

    def test_one_reset_after_first_reading(self):
        capture = PREFIX + boot(1)
        result = verify(capture, interrupt=True, boots=1)
        self.assertEqual(result["interrupted_ms"], 4640)
        self.assertEqual(result["first_ms"], [4800])
        self.assertEqual(result["co2_ppm"], (601, 601))
        with self.assertRaises(ValueError):
            verify(capture, boots=1)
        for bad in (FLASH + boot(1), PREFIX, capture.replace("RESET\n", ""),
                    capture.replace("RESET\n", "RESET\nRESET\n"), capture.replace("4640", "230"),
                    capture.replace("sample=1 elapsed", "sample=2 elapsed", 1),
                    capture.replace("RESET\n", "AIR PASS\nRESET\n")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad, interrupt=True, boots=1)


if __name__ == "__main__":
    unittest.main()
