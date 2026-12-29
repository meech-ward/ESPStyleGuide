"""Verify both endpoints and ensure a damaged transcript cannot earn credit."""
import gzip
import json
from pathlib import Path
import unittest

import replay

ARCHIVE = Path(__file__).resolve().parent / "results"
IMAGES = json.loads((ARCHIVE / "images.json").read_text())


def saved(name):
    return (ARCHIVE / (name + ".txt")).read_text(encoding="ascii")


class Evidence(unittest.TestCase):
    def test_runs(self):
        for name, rates, mode in (("batchrate", [2, 5, 10] * 2, "F"), ("overload", [25], "F"),
                                  ("baseline", [2, 5, 10] * 2, "S")):
            trials = replay.check(saved(name), IMAGES, rates, writes=mode)
            self.assertEqual([t["ap"]["fps"] for t in trials], rates)
        self.assertEqual(replay.check(saved("overload"), IMAGES, [25], writes="F")[0]["late"]["late200"], 493)

    def test_restart(self):
        good, partial, again = replay.check(saved("restart"), IMAGES, [5] * 3, restart=True, writes="F")
        self.assertNotIn("ap", partial)
        self.assertTrue(partial["station"]["error"])
        self.assertNotEqual(good["station"]["run"], again["station"]["run"])

    def test_recordings(self):
        for name, mode, missed in (("split", "S", 0), ("joined", "J", 268)):
            trial, = replay.check(saved(name), IMAGES, [5], dump=True, writes=mode)
            self.assertEqual(trial["late"]["late200"], missed)
            self.assertEqual(len(trial["timing"]["audio_us"]), 500)
            self.assertEqual(len(trial["timing"]["video_us"]), 50)

    def test_recordings_match_wire(self):
        try:
            import clip
        except ModuleNotFoundError as error:
            if error.name == "PIL":
                self.skipTest("Pillow not installed")
            raise
        for name, mode in (("split", "S"), ("joined", "J")):
            trial, = replay.check(saved(name), IMAGES, [5], dump=True, writes=mode)
            with gzip.open(ARCHIVE / (name + ".bin.gz"), "rb") as source:
                frames, pcm = clip.verify(source, 5, trial["ap"]["crc"])
                self.assertEqual(sum(map(len, frames)) + len(pcm), trial["ap"]["bytes"])
        with gzip.open(ARCHIVE / "initial/bars.bin.gz", "rb") as source:
            clip.verify(source, 5, 2715237388)

    def test_datagrams(self):
        original = json.loads((ARCHIVE / "combined-images.json").read_text())
        for name, sound, frames in (("datagrams", 2894, 276), ("repeat", 2988, 298)):
            trials = replay.datagrams(saved(name), original, "UUUUUU")
            self.assertEqual(sum(t["ap"]["audio"] for t in trials), sound)
            self.assertEqual(sum(t["ap"]["video"] for t in trials), frames)
        final = json.loads((ARCHIVE / "pacing-images.json").read_text())
        with self.assertRaisesRegex(ValueError, "station UDP END .* at line 34"):
            replay.datagrams(saved("incomplete-udp"), final, "VUUVUVVU")
        for name, order, expected in (
            ("pacing", "UVVUVUUV", [(1906, 183, 1, 0), (1938, 187, 1, 4)]),
            ("reverse", "VUUVUVVU", [(1960, 193, 4, 0), (1931, 183, 2, 7)]),
        ):
            raw = saved(name)
            trials = replay.datagrams(raw, final, order)
            self.assertEqual("".join(t["mode"] for t in trials), order)
            self.assertRaises(ValueError, replay.datagrams, raw, final, order[::-1])
            for mode, totals in zip("UV", expected):
                rows = [trial["ap"] for trial in trials if trial["mode"] == mode]
                self.assertEqual(tuple(sum(row[key] for row in rows)
                                       for key in ("audio", "video", "audio_late", "video_late")), totals)
            gap = " audio_gap_us=" + str(trials[0]["ap"]["audio_gap_us"]) + " "
            bad = raw.replace(gap, " audio_gap_us=15000000 ")
            self.assertRaisesRegex(ValueError, "Impossible receiver gap", replay.datagrams, bad, final, order)
            for field in ("audio_lost", "video_late", "fragments", "video_gap_us", "bytes"):
                bad = raw.replace(" " + field + "=", " " + field + "=9", 1)
                self.assertRaises(ValueError, replay.datagrams, bad, final, order)
        replay.check(saved("final-tcp"), final, [5, 5], writes="F")

    def test_current_firmware(self):
        images = json.loads((ARCHIVE / "session-images.json").read_text())
        raw = saved("guarded")
        trials = replay.datagrams(raw, images, "UVVU")
        self.assertEqual([t["sent"]["run"] for t in trials], [1, 2, 3, 4])
        self.assertEqual([sum(t["ap"][key] for t in trials)
                          for key in ("audio", "video", "audio_late", "video_late")], [1990, 197, 0, 1])
        # Both endpoints agree on the wrong run. The USB schedule still catches it.
        with self.assertRaisesRegex(ValueError, "Wrong UDP trial number"):
            replay.datagrams(raw.replace(" run=1 ", " run=9 "), images, "UVVU")
        tcp = replay.check(saved("guarded-tcp"), images, [5, 5], writes="F")
        self.assertEqual([t["late"]["late200"] for t in tcp], [61, 184])

    def test_bad_evidence(self):
        raw = saved("joined")
        lines = raw.splitlines(keepends=True)
        for index, line in enumerate(lines):
            for bad in (lines[:index] + lines[index + 1:], lines[:index] + [line] + lines[index:]):
                self.assertRaises(ValueError, replay.check, "".join(bad), IMAGES, [5], True, False, "J")
        for old, new in (("late200=268", "late200=267"), ("audio_us=0,", "audio_us=1,"),
                         ("taken=50", "taken=51"), ("released=50", "released=49"),
                         ("mic=0", "mic=1"), ("dma=0", "dma=1"), ("crc=4084901452", "crc=1"),
                         ("writes=J", "writes=S"), ("fps=5", "fps=2"), ("error=0", "error=1")):
            self.assertIn(old, raw)
            self.assertRaises(ValueError, replay.check, raw.replace(old, new, 1), IMAGES, [5], True, False, "J")
        for name in ("join-timeout", "initial/ready-race", "initial/nodelay"):
            self.assertRaises(ValueError, replay.check, saved(name), IMAGES, [5])


if __name__ == "__main__":
    unittest.main()
