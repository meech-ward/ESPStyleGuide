import unittest

from report import analyze

ELF = "4e" * 32


def log():
    lines = [f"PACE ready elf={ELF}"]
    order = [0, 1, 2, 3]
    for block in range(12):
        for mode in order:
            phase = block % 4 * 2500
            save = "700,400,1,1" if mode & 1 else "450,0,0,0"
            release = "6200,5699,1,1" if mode & 2 else "800,0,0,0"
            lines.append(f"PACE n={len(lines)} phase_us={phase} read_first={mode & 1} wait_first={mode >> 1} "
                         f"save={save} release={release}")
        order = order[1:] + order[:1]
    lines.append("PACE done depth=0 bytes=2880 erases=0")
    return ("\n".join(lines) + "\n").encode()


class Pacing(unittest.TestCase):
    def test_counts(self):
        events = analyze(log(), ELF)["operations"]
        self.assertEqual([e["calls"] for e in events.values()], [24] * 4)
        self.assertEqual([e["delayed"] for e in events.values()], [0, 24, 0, 24])
        self.assertEqual(events["delayed_release"]["median_outside_wait_us"], 501)

    def test_phase_scope(self):
        # One altered wait belongs to the first of the three 2.5 ms groups only.
        rows = log().splitlines()
        for i in range(5, 9):
            rows[i] = rows[i].replace(b"6200,5699,1,1", b"800,0,0,0")
        phases = analyze(b"\n".join(rows), ELF)["phases"]
        self.assertEqual([p["offset_us"] for p in phases], [0, 2500, 5000, 7500])
        for phase in phases:
            self.assertEqual([s["calls"] for s in phase["operations"].values()], [6] * 4)
        self.assertEqual([p["operations"]["delayed_release"]["delayed"] for p in phases], [6, 4, 6, 6])

    def test_different_observation_can_pass(self):
        changed = log().replace(b"6200,5699,1,1", b"512,0,0,0")
        self.assertEqual(analyze(changed, ELF)["operations"]["delayed_release"]["delayed"], 0)
        self.assertNotEqual(analyze(changed, ELF)["sha256"], analyze(log(), ELF)["sha256"])

    def test_invalid(self):
        for old, new in [(b"6200,5699", b"100,5699"), (b"400,1,1", b"400,0,0"),
                         (b"1,1 ", b"1,2 "), (b"read_first=0", b"read_first=1"),
                         (b"n=21 ", b"n=2 "), (b"phase_us=7500", b"phase_us=0"),
                         (b"2880", b"2892"), (ELF.encode(), b"0" * 64)]:
            self.assertIn(old, log())
            with self.subTest(old=old), self.assertRaises(ValueError):
                analyze(log().replace(old, new, 1), ELF)


if __name__ == "__main__":
    unittest.main()
