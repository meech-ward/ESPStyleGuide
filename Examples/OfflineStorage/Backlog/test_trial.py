"""Pack and verify a complete, synthetic monitor plus timing panel observation."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_report import FILES, COST, LIVE, SEED, refusal, sample
from trial import FILES as NAMES, packet, verify


IMAGES = f"public_ca sha256={'c' * 64}\n" + "".join(f"  ELF sha256={i * 64}\n" for i in "0123")
DEST = sha256(("telemetry.test/" + "c" * 64).encode()).hexdigest()[:16]


def fixture(folder):
    for name, data in FILES.items():
        # Keep six synthetic refusals in the smaller unit fixture, then
        # add eleven more conversions here, including six more refusals.
        updated = []
        for line in data.splitlines():
            if line.startswith((f"{LIVE},", f"ARCHIVE boot={LIVE}", f"STORE released boot={LIVE}",
                                f"SEND boot={LIVE}", f"STORE saved boot={LIVE}", "ROOM seq=7", "ROOM seq=8")):
                for seq in (7, 8):
                    line = line.replace(f"{LIVE},{seq},", f"{LIVE},{seq + 6},")
                    line = line.replace(f"seq={seq} ", f"seq={seq + 6} ")
                line = line.replace("35000", "65000").replace("47000", "70000")
            if line == "WIFI source=ok":
                for i in range(7, 13):
                    updated.extend([sample(1).replace("seq=1 ms=5000", f"seq={i} ms={i * 5000}"), refusal(i)])
            updated.append(line)
        for i in range(15, 20):
            key = f"boot={LIVE} seq={i}"
            if name == "server.txt":
                updated.append(f"ARCHIVE {key} effect=stored")
            elif name == "readings.csv":
                updated.append(f"{LIVE},{i},{i * 5000},500,-125,17000")
            else:
                updated.extend([f"ROOM seq={i} ms={i*5000} ppm=500 temp_mc=-125 rh_milli=17000 "
                                "rev=1 limit=900 streak=0 archive=queued stack=3000 minimum=200000",
                                f"STORE saved {key} depth=1 {COST}", f"SEND {key} result=ack {COST}",
                                f"STORE released {key} depth=0 {COST}"])
        (folder / name).write_text("\n".join(updated) + "\n")
    (folder / "identity.txt").write_text(f"WIFI READY target=esp32c6 app=air_display elf={'2'*64}\n")
    (folder / "preload.txt").write_text(f"PRELOAD ready elf={'0'*64} destination={DEST}\n"
                                        f"PRELOAD complete boot={SEED} count=3969 depth=3969 us=10\n")
    lines = []
    for n, timeout in enumerate([1200, 2000, 2000, 1200], 1):
        lines.extend([f"POLL n={n} timeout_ms={timeout} elapsed_ms=100 result=ok",
                      f"DISPLAY state=LIVE seq={n+10} age_s=1 page=0 draw_us=50 hash=00000000 "
                      f"stack=4000 worker=5000 heap=100000 dma=81920 poll={n} boot={LIVE} "
                      "ppm=500 temp_mc=-125 rh_milli=17000"])
    (folder / "panel.txt").write_text("\n".join(lines) + "\n")


class Trial(unittest.TestCase):
    def test_full(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            path = folder / "capture.zip"

            def check(directory):
                return verify(directory, IMAGES)

            result = packet.pack(folder, path, NAMES, check)
            with ZipFile(path) as zipped:
                self.assertEqual(zipped.namelist(), list(NAMES))
            self.assertEqual(result["display"]["live_despite_rejection"], [11, 12])
            self.assertEqual(result, packet.replay(path, NAMES, check))
            with self.assertRaisesRegex(ValueError, "wrong preloader"):
                verify(folder, IMAGES.replace("c"*64, "a"*64))
            with (folder / "panel.txt").open("a") as stream:
                print("unrecognized", file=stream)
            with self.assertRaisesRegex(ValueError, "invalid display record"):
                packet.pack(folder, folder / "extra.zip", NAMES, check)


if __name__ == "__main__":
    unittest.main()
