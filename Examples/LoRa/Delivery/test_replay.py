import tempfile
import unittest
from pathlib import Path

from replay import verify


TX, RX = "ab" * 32, "cd" * 32
BITS = "00111010"  # ID 4 contributes one, so applying it twice changes the sum.
ACK = [f"ack id={i} value={bit} ms=115" for i, bit in enumerate(BITS, 1)]
APPLY = [f"apply id={i} value={BITS[i - 1]} sum={total}" for i, total in enumerate("00123344", 1)]
MISSES = [f"missed id=4 try={i} ms=410" for i in (1, 2, 3)]
END = "end stack=3200"
TX_DONE, RX_DONE = ["state first=9 used=0", END], ["state last=8 sum=4", END]
QUEUE, LEDGER = "state first=4 used=5", "state last=4 sum=2"
RX_BOOT = b"rx RCP restarted reason=software\n"
TX_BOOT = b"tx RCP restarted reason=software\n"


def fixture(folder, mode, reverse=False):
    boots = {"clean": b"", "tx": TX_BOOT, "rx": RX_BOOT, "both": RX_BOOT + TX_BOOT}
    (folder / "restarts.log").write_bytes(boots[mode])
    c6 = f"ready chip=esp32c6 elf={TX}"
    s3 = f"ready chip=esp32s3 elf={RX}"
    if reverse:
        c6, s3 = s3, c6

    def write(phase, side, action, events):
        ready = c6 if side == "TX" else s3
        payload = " " + BITS if phase == "first" and side == "TX" else ""
        lines = [ready, f"begin {side} {action} 12ab34cd{payload}", *events]
        (folder / f"{phase}-{side.lower()}.txt").write_text("".join(f"RCP {s}\n" for s in lines))

    tx = ["state first=1 used=8", "overflow refused=1"] + ACK[:3]
    rx = ["state last=0 sum=0"] + APPLY[:4]
    if mode == "clean":
        write("first", "TX", "SEED", tx + ACK[3:] + TX_DONE)
        write("first", "RX", "SEED", rx + APPLY[4:] + RX_DONE)
    else:
        if mode == "tx":
            write("first", "TX", "CUT", tx + [ACK[3], "cut after=ack id=4"])
            write("first", "RX", "SEED", rx + [LEDGER, END])
        else:
            write("first", "RX", "CUT", rx + ["cut after=commit id=4"])
            if mode == "both":
                write("first", "TX", "CUT", tx + [MISSES[0], "cut after=miss id=4"])
            else:
                write("first", "TX", "SEED", tx + MISSES + [QUEUE, END])
        write("resume", "TX", "RESUME", [QUEUE] + ACK[3:] + TX_DONE)
        write("resume", "RX", "RESUME", [LEDGER, "repeat id=4 value=1 sum=2"] + APPLY[4:] + RX_DONE)
    write("inspect", "TX", "INSPECT", TX_DONE)
    write("inspect", "RX", "INSPECT", RX_DONE)


class Replay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def check(self, mode):
        verify(self.folder, mode, "esp32c6", TX, RX, BITS)

    def test_all_modes(self):
        for mode in ("clean", "tx", "rx", "both"):
            fixture(self.folder, mode)
            self.check(mode)
            with self.assertRaises(ValueError):
                self.check("rx" if mode != "rx" else "tx")
            fixture(self.folder, mode, reverse=True)
            verify(self.folder, mode, "esp32s3", RX, TX, BITS)
            with self.assertRaises(ValueError):
                self.check(mode)

    def test_missing_or_stray_resume(self):
        fixture(self.folder, "clean")
        (self.folder / "resume-rx.txt").write_text("")
        with self.assertRaises(ValueError):
            self.check("clean")
        fixture(self.folder, "both")
        (self.folder / "resume-tx.txt").unlink()
        with self.assertRaises(ValueError):
            self.check("both")

    def test_exact_restart_record(self):
        log = self.folder / "restarts.log"
        for mode, invalid in (
            ("clean", [b"\n", RX_BOOT]),
            ("rx", [b"", TX_BOOT, RX_BOOT * 2, RX_BOOT.rstrip()]),
            ("tx", [RX_BOOT, TX_BOOT.replace(b"software", b"poweron")]),
            ("both", [RX_BOOT, TX_BOOT, TX_BOOT + RX_BOOT, RX_BOOT + TX_BOOT + b"\n"]),
        ):
            fixture(self.folder, mode)
            log.unlink()
            with self.assertRaises(ValueError):
                self.check(mode)
            for content in invalid:
                log.write_bytes(content)
                with self.subTest(mode=mode, content=content), self.assertRaises(ValueError):
                    self.check(mode)

    def test_consistently_invalid_identity(self):
        fixture(self.folder, "clean")
        for path in self.folder.glob("*.txt"):
            path.write_text(path.read_text().replace("12ab34cd", "00000000"))
        with self.assertRaises(ValueError):
            self.check("clean")
        fixture(self.folder, "clean")
        for path in self.folder.glob("*-tx.txt"):
            path.write_text(path.read_text().replace(TX, TX[:16]))
        with self.assertRaises(ValueError):
            verify(self.folder, "clean", "esp32c6", TX[:16], RX, BITS)

    def test_missing_or_repeated_rows(self):
        for mode in ("clean", "tx", "rx", "both"):
            fixture(self.folder, mode)
            for path in self.folder.glob("*.txt"):
                lines = path.read_text().splitlines(keepends=True)
                for i, line in enumerate(lines):
                    for edit in ([], [line, line]):
                        path.write_text("".join(lines[:i] + edit + lines[i + 1:]))
                        with self.subTest(mode=mode, file=path.name, i=i), self.assertRaises(ValueError):
                            self.check(mode)
                path.write_text("".join(lines))

    def test_changed_evidence(self):
        fixture(self.folder, "rx")
        for file, old, new in (
            ("first-tx", TX, TX[:-1]), ("inspect-rx", RX, TX),
            ("first-tx", BITS, "11111111"), ("first-rx", "CUT", "SEED"),
            ("first-tx", "refused=1", "refused=0"), ("first-tx", "ms=410", "ms=399"),
            ("first-tx", "try=2", "try=3"), ("resume-tx", "ms=115", "ms=681"),
            ("resume-tx", QUEUE, "state first=5 used=4"), ("resume-rx", "12ab34cd", "12ab34ce"),
            ("resume-rx", "repeat", "apply"), ("resume-rx", "value=1 sum=2", "value=1 sum=3"),
            ("resume-rx", LEDGER, "state last=3 sum=1"), ("resume-tx", "id=4", "id=5"),
            ("inspect-rx", "sum=4", "sum=5"), ("inspect-tx", "stack=3200", "stack=4097"),
        ):
            path = self.folder / f"{file}.txt"
            original = path.read_text()
            self.assertIn(old, original)
            path.write_text(original.replace(old, new))
            with self.subTest(file=file, old=old), self.assertRaises(ValueError):
                self.check("rx")
            path.write_text(original)


if __name__ == "__main__":
    unittest.main()
