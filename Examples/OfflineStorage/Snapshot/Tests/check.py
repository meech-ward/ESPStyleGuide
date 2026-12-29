"""Compare the host reader with independent expectations for the test-only C6 preload."""
from pathlib import Path
from subprocess import PIPE, check_output, run
from tempfile import TemporaryDirectory
import unittest


HEADER = b"destination,boot,sequence,time_ms,ppm,temp_mc,rh_milli\n"
SIZE = 256 * 1024


def row(i):
    return (f"08cdef8765432100,00001234abcdef00,{i},{5000*i},{400+i%700},"
            f"{20000+i%1000},{40000+i%5000}\n").encode()


class Snapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory(dir=".build")
        cls.addClassCleanup(scratch.cleanup)
        cls.folder = Path(scratch.name).resolve()
        cls.reader = cls.folder / "read"
        cls.fixture = cls.folder / "fixture"
        run(["./compile.sh", "read.cpp", "-o", cls.reader], check=True)
        run(["./compile.sh", "Tests/fixture.cpp", "-I../Preload/main",
             "-DROOM_DESTINATION=0x08cdef8765432100ULL", "-o", cls.fixture], check=True)
        cls.full = check_output([cls.fixture])

    def decode(self, data, expected=None, *, cli=False):
        path = self.folder / "plain outbox.bin"
        path.write_bytes(data)
        before = path.stat().st_mtime_ns
        reader = Path("read.sh").resolve() if cli else self.reader
        result = run([reader, path.name], cwd=self.folder, stdout=PIPE, stderr=PIPE)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(path.stat().st_mtime_ns, before)
        if expected is None:
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr.startswith(b"Snapshot: "), result.stderr)
            self.assertEqual(result.stdout, b"")
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, HEADER + expected)

    def test_full_preload(self):
        self.decode(self.full, b"".join(map(row, range(1, 3970))), cli=True)

    def test_blank_media(self):
        self.decode(b"\xff" * SIZE, b"")

    def test_first_identity_repair(self):
        image = bytearray(b"\xff" * SIZE)
        image[:2] = self.full[:2]
        self.decode(image, b"")  # Repair only the in-memory copy.
        image[64:128] = self.full[64:128]
        self.decode(image)  # No repair allowed with a programmed slot.
        image[24] = 0xfe  # First identity was sealed on the original board.
        self.decode(image, row(1))
        image[24] = 0xfc
        self.decode(image)

    def test_fully_released(self):
        retired = bytearray(b"\xff" * SIZE)
        retired[:12] = self.full[:12]  # Initial sector identity.
        retired[64:128] = self.full[64:128]
        retired[64 + 52:64 + 60] = b"\x00" * 4 + b"\xfe\xff\xff\xff"
        self.decode(retired, b"")
        retired[64] ^= 1  # A released payload is no longer owed.
        retired[128:192] = self.full[128:192]
        self.decode(retired, row(2))
        retired[64 + 56] = 0xfc  # Its release marker still matters.
        self.decode(retired)

    def test_interrupted_sector_handoff(self):
        # Power failed after installing the second identity, before closing its predecessor.
        handoff = bytearray(b"\xff" * SIZE)
        handoff[:4096 + 12] = self.full[:4096 + 12]
        handoff[20:24] = b"\xff" * 4
        self.decode(handoff, b"".join(map(row, range(1, 64))))

    def test_wrong_length_or_corrupt(self):
        for data in (b"", self.full[:-1], self.full + b"\xff", bytes(SIZE)):
            with self.subTest(length=len(data)):
                self.decode(data)
        damaged = bytearray(self.full)
        damaged[63 * 4096 - 64] ^= 1  # Last committed sample in sector 62.
        self.decode(damaged)

    def test_interrupted_writes(self):
        partial = bytearray(self.full)
        # The first acknowledgement has only intent. The second body never got a commit.
        # The third commit lost power with only one bit programmed.
        partial[64 + 52] = 0xfe
        partial[128 + 48:128 + 52] = b"\xff" * 4
        partial[192 + 48:192 + 52] = b"\xfe\xff\xff\xff"
        self.decode(partial, row(1) + b"".join(map(row, range(3, 3970))))
        partial[192] ^= 1  # A marked commit still needs a valid body.
        self.decode(partial)

    def test_wrap_preserves_pending_order(self):
        wrapped = check_output([self.fixture, "wrap"])
        new = b"".join(f"0000000000000007,ffffffffffffffff,{i},{7000*i},450,-9000,0\n".encode()
                       for i in range(1, 65))
        self.decode(wrapped, row(3969) + new)


if __name__ == "__main__":
    unittest.main()
