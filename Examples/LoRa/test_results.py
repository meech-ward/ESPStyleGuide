"""Replay the three wired-probe revisions independently of the SDK and USB host."""

from pathlib import Path
import unittest

from replay import PROFILES, verify


ROOT = Path(__file__).resolve().parent

# Original ELFs from images.sha256 at 9125701. Temporary diagnostic ELFs
# were verified at flash time. Retain their expected digests independently
# of the serial responses. Only the final firmware is in images.sha256 now.
ORIGINAL = {
    "s3-b2b": "4108147620f2b08d8a3d368022a77dffb0d75c9815fda503e754b2203d6077e6",
    "c6-header": "0a6384f84ce1d42fff1fbafdf2f58b24e80f885d6663c05eb01fa7c361b9f3c5",
}
DIAGNOSTIC = {
    "s3-b2b": "bfd0448ea54106aa2af04c545222001780cf08f6137a3ab721d62f53eb38434f",
    "c6-header": "18bfde7d5a45b049da5337dd36c98e07d90b149978f7f470b30540269ac5a0e2",
}

# These are the exact observations on this bench. New probes need only
# satisfy replay.verify, which disregards the bytes clocked during writes.
FAILURE = "WIO step=reset-status rx=aa2a00 result=command"
AFTER_STANDBY = [
    "WIO step=standby-rc rx=aaaa00 result=ok",
    "WIO step=standby-status rx=a22200 result=ok",
    "WIO step=set-gfsk rx=a2a200 result=ok",
    "WIO step=check-gfsk rx=a2a200 result=ok",
    "WIO step=set-lora rx=a2a200 result=ok",
    "WIO step=check-lora rx=a2a201 result=ok",
    "WIO ready mode=standby-rc type=lora",
]


def current_elf(profile):
    chip = "esp32c6" if profile == "c6-header" else "esp32s3"
    path = f".build/{profile}/{chip}/wio_probe.elf"
    entries = (line.split() for line in (ROOT / "images.sha256").read_text().splitlines())
    digest, = [value for value, filename in entries if filename == path]
    return digest


class WiredResults(unittest.TestCase):
    def runs(self, profile, phase, elf, steps, count):
        path = ROOT / "results" / f"{profile}-{phase}.txt"
        lines = path.read_text(encoding="ascii").splitlines()
        expected = [f"WIO begin {PROFILES[profile]} elf={elf}", *steps]
        self.assertEqual(len(lines), len(expected) * count, path.name)
        for i in range(0, len(lines), len(expected)):
            run = lines[i:i + len(expected)]
            self.assertEqual(run, expected, f"{path.name} at line {i + 1}")
            yield run

    def test_original_stops_on_first_status(self):
        for profile, elf in ORIGINAL.items():
            for run in self.runs(profile, "original", elf, [FAILURE], 3):
                with self.assertRaises(ValueError):
                    verify(run, profile, elf)

    def test_diagnostic_continues_after_initial_error_only(self):
        for profile, elf in DIAGNOSTIC.items():
            for run in self.runs(profile, "diagnostic", elf, [FAILURE, *AFTER_STANDBY], 1):
                with self.assertRaises(ValueError):
                    verify(run, profile, elf)
                verify([run[0], *run[2:]], profile, elf)

    def test_final_requires_all_three_good_reads(self):
        for profile in ORIGINAL:
            elf = current_elf(profile)
            for run in self.runs(profile, "final", elf, AFTER_STANDBY, 5):
                verify(run, profile, elf)
                # Preserve the payload and claimed verdict while changing the status.
                for i in (2, 4, 6):
                    altered = run.copy()
                    prefix, response = altered[i].split(" rx=")
                    altered[i] = f"{prefix} rx={response[:2]}2a{response[4:]}"
                    with self.assertRaises(ValueError):
                        verify(altered, profile, elf)


if __name__ == "__main__":
    unittest.main()
