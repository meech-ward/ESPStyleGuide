"""Synthetic examples only. Never write a card in the host suite."""
import unittest

from report import analyze

ELF = "a" * 64
HELLO = f"FILE sdk=v6.1.1 chip=esp32s3 flash=8388608 psram=8388608 elf={ELF}\n"
ROWS = "".join(f"FILE chunk={n} write_us={n * 100} read_us=1000\n" for n in range(1, 257))
TAIL = " close_errno=0 unmount=0 release=0 total_us=4000000 heap=200000 stack=4096\n"
OK = HELLO + ROWS + "FILE step=ok code=0 accepted=1048576 verified=1048576 sync_us=400" + TAIL + "END PASS\n"
EXISTS = HELLO + "FILE step=create code=17 accepted=0 verified=0 sync_us=-1" + TAIL + "END FAIL\n"


class FileTest(unittest.TestCase):
    def test_complete(self):
        result = analyze(OK.encode(), ELF, "complete")
        self.assertEqual(result["write_us"], dict(total=3289600, median=12850, p95=24400,
                                                  max=25600, worst_chunk=256, at_least_20_ms=57))
        self.assertEqual(result["read_us"]["at_least_20_ms"], 0)
        self.assertEqual(result["sync_us"], 400)

    def test_exists(self):
        self.assertEqual(analyze(EXISTS.encode(), ELF, "exists")["result"], "exists")
        for text in (OK, EXISTS.replace("17 ", "28 "), EXISTS.replace("FAIL", "PASS"),
                     EXISTS.replace("accepted=0", "accepted=1")):
            with self.assertRaises(ValueError):
                analyze(text.encode(), ELF, "exists")

    def test_incomplete_or_contradictory(self):
        for bad in (EXISTS, OK[:-1], OK.replace("chunk=2 ", "chunk=1 "), OK.replace(ELF, "b" * 64),
                    OK.replace("chunk=3 ", "rst:\nFILE chunk=3 "), OK.replace("PASS", "FAIL"),
                    OK.replace("verified=1048576", "verified=1048575"), OK.replace("unmount=0", "unmount=1"),
                    OK.replace("total_us=4000000", "total_us=3000000"), OK.replace("sync_us=400", "sync_us=0")):
            with self.assertRaises(ValueError):
                analyze(bad.encode(), ELF, "complete")


if __name__ == "__main__":
    unittest.main()
