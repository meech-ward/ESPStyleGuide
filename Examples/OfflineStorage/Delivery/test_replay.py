"""Exercise the delivery evidence checks independently of the saved checksum."""
from contextlib import closing
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from replay import replay
from export import extract
from suite import check_refusals


A = "000000000000000a"
B = "000000000000000b"
ELF = "1" * 64
COST = "us=123 stack=2048"
SETUP = "TIME OK\nWIFI lease\nROOM HTTP status=0 port=80\nWIFI source=ok"
DOWN = "WIFI disconnected reason=8 rssi=-60"


def reading(seq, ms):
    return (f"ROOM seq={seq} ms={ms} ppm=500 temp_mc=-125 rh_milli=17000 "
            "rev=1 limit=900 streak=0 archive=queued stack=3000 minimum=200000")


FILES = {
    "01.txt": f"""ROOM boot={A} storage=0 station=0 elf={ELF}
STORE ready depth=0 capacity=3
{SETUP}
STORE saved boot={A} seq=1 depth=1 {COST}
{reading(1, 5000)}
SEND boot={A} seq=1 result=transport {COST}
{reading(2, 9900)}
STORE saved boot={A} seq=2 depth=2 {COST}
""",
    "02.txt": f"""ROOM boot={B} storage=0 station=0 elf={ELF}
STORE ready depth=2 capacity=3
{SETUP}
{reading(1, 5050)}
SEND boot={A} seq=1 result=ack {COST}
STORE saved boot={B} seq=1 depth=3 {COST}
STORE released boot={A} seq=1 depth=2 {COST}
SEND boot={A} seq=2 result=busy {COST}
SEND boot={A} seq=2 result=ack {COST}
STORE released boot={A} seq=2 depth=1 {COST}
SEND boot={B} seq=1 result=ack {COST}
STORE released boot={B} seq=1 depth=0 {COST}
""",
    "server.txt": f"""ARCHIVE boot={A} seq=1 effect=stored
ARCHIVE boot={A} seq=1 effect=repeat
ARCHIVE boot={A} seq=2 effect=busy
ARCHIVE boot={A} seq=2 effect=stored
ARCHIVE boot={B} seq=1 effect=stored
""",
    "readings.csv": f"""boot,sequence,time_ms,ppm,temp_mc,rh_milli
{B},1,5050,500,-125,17000
{A},1,5000,500,-125,17000
{A},2,9900,500,-125,17000
""",
}


class Replay(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name, text in FILES.items():
            (self.folder / name).write_text(text)

    def alter(self, name, old, new):
        self.assertIn(old, FILES[name])
        (self.folder / name).write_text(FILES[name].replace(old, new, 1))
        return replay(self.folder)

    def test_scoped_offline_export(self):
        raw = self.folder / "capture"
        raw.write_text((FILES["01.txt"] + FILES["02.txt"]).replace("WIFI lease", "WIFI ip=192.0.2.10"))
        server = self.folder / "pi"
        server.write_text(FILES["server.txt"] + f"ARCHIVE boot={B} seq=2 effect=stored\n")
        database = self.folder / "backup"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE readings(boot,sequence,time_ms,ppm,temp_mc,rh_milli)")
            db.executemany("INSERT INTO readings VALUES(?,?,?,500,-125,17000)",
                           [(B, 1, 5050), (A, 1, 5000), (A, 2, 9900), (B, 2, 9950)])
        out = self.folder / "export"
        self.assertEqual(extract(raw, server, database, out), replay(self.folder))
        for name, expected in FILES.items():
            self.assertEqual((out / name).read_text(), expected)

        # The final boot releases old work before its first conversion. Later
        # rows in the live database and receiver log are outside this interval.
        recovery = f"""ROOM boot={B} storage=0 station=0 elf={ELF}
STORE ready depth=2 capacity=3
{SETUP}
SEND boot={A} seq=1 result=ack {COST}
STORE released boot={A} seq=1 depth=1 {COST}
SEND boot={A} seq=2 result=busy {COST}
SEND boot={A} seq=2 result=ack {COST}
STORE released boot={A} seq=2 depth=0 {COST}
"""
        raw.write_text((FILES["01.txt"] + recovery).replace("WIFI lease", "WIFI ip=192.0.2.10"))
        result = extract(raw, server, database, self.folder / "old-only")
        self.assertEqual((result["readings"], result["boots"][1]["saved"]), (2, 0))
        raw.write_text(raw.read_text() + "unrecognized private text\n")
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            extract(raw, server, database, self.folder / "other")

    def test_single_boot_and_lost_connection(self):
        (self.folder / "01.txt").write_text(FILES["01.txt"] + f"""{DOWN}
WIFI lease
SEND boot={A} seq=1 result=ack {COST}
STORE released boot={A} seq=1 depth=1 {COST}
SEND boot={A} seq=2 result=ack {COST}
STORE released boot={A} seq=2 depth=0 {COST}
""")
        (self.folder / "02.txt").unlink()
        (self.folder / "readings.csv").write_text(FILES["readings.csv"].replace(f"{B},1,5050,500,-125,17000\n", ""))
        server = f"ARCHIVE boot={A} seq=1 effect=stored\nARCHIVE boot={A} seq=2 effect=stored\n"
        (self.folder / "server.txt").write_text(server)
        result = replay(self.folder)
        self.assertEqual((result["readings"], result["retries"]), (2, 1))
        self.assertEqual(result["receiver"]["effects"], {"stored": 2})
        with self.assertRaisesRegex(ValueError, "contradicts"):
            (self.folder / "server.txt").write_text(server + f"ARCHIVE boot={A} seq=2 effect=repeat\n")
            replay(self.folder)

    def test_two_boot_recovery(self):
        result = replay(self.folder)
        self.assertEqual((result["readings"], result["released"], result["retries"]), (3, 3, 2))
        self.assertEqual(result["max_depth"], 3)
        self.assertEqual(result["receiver"], dict(
            stored=3, effects=dict(stored=3, repeat=1, busy=1), needs_interrupted_send=[]))
        first, second = result["boots"]
        self.assertEqual((first["saved"], first["depth"], first["longest_interval_ms"]), (2, 2, 4900))
        self.assertEqual((second["recovered"], second["released"]), (2, 3))

    def test_reset_after_commit_without_send_completion(self):
        result = self.alter("01.txt", f"SEND boot={A} seq=1 result=transport {COST}\n", "")
        self.assertEqual(result["receiver"]["needs_interrupted_send"], [[A, 1]])
        self.assertEqual(result["retries"], 1)
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.alter("server.txt", "effect=repeat", f"effect=repeat\nARCHIVE boot={A} seq=1 effect=repeat")

    def test_reset_can_only_interrupt_an_eligible_head(self):
        # Dropping before the first save precludes a PUT. Dropping just
        # after the save could strand a PUT that reached the recorder.
        waiting = FILES["01.txt"].replace(f"SEND boot={A} seq=1 result=transport {COST}\n", "")
        for before in (SETUP + "\n" + DOWN, "TIME OK\nWIFI lease\nROOM HTTP status=0 port=80", ""):
            with self.subTest(before=before):
                (self.folder / "01.txt").write_text(waiting.replace(SETUP + "\n", before + "\n" if before else ""))
                with self.assertRaisesRegex(ValueError, "contradicts"):
                    replay(self.folder)
        (self.folder / "01.txt").write_text(waiting + DOWN + "\n")
        self.assertEqual(replay(self.folder)["receiver"]["needs_interrupted_send"], [[A, 1]])
        # The same offline reset can have valid pending records that were
        # first seen by the receiver after a new boot.
        (self.folder / "01.txt").write_text(waiting.replace(SETUP, SETUP + "\n" + DOWN))
        result = self.alter("server.txt", f"ARCHIVE boot={A} seq=1 effect=repeat\n", "")
        self.assertEqual(result["receiver"]["needs_interrupted_send"], [])

    def test_offline_restart_capture_disallows_extra_repeat(self):
        root = Path(__file__).parent / "results/restart"
        for name in FILES:
            (self.folder / name).write_bytes((root / name).read_bytes())
        self.assertEqual(replay(self.folder)["receiver"]["needs_interrupted_send"], [])
        path = self.folder / "server.txt"
        events = path.read_text().splitlines()
        row = next(i for i, line in enumerate(events) if " seq=4 effect=stored" in line)
        events.insert(row + 1, events[row].replace("stored", "repeat"))
        path.write_text("\n".join(events) + "\n")
        with self.assertRaisesRegex(ValueError, "contradicts"):
            replay(self.folder)

    def test_no_delivery_during_failed_open(self):
        send = f"SEND boot={A} seq=1 result=transport {COST}"
        failed = "ARCHIVE open tls=0 flags=0"
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.alter("01.txt", send, failed)
        # After a logged failure a retry could again be in flight.
        result = self.alter("01.txt", send, failed + "\n" + send)
        self.assertEqual(result["receiver"]["needs_interrupted_send"], [[A, 1]])
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.alter("01.txt", send, failed + "\n" + DOWN + "\n" + send)

    def test_slow_probe_reopens_only_the_held_head(self):
        send = f"SEND boot={A} seq=1 result=ack {COST}"
        refused = send.replace("result=ack", "result=refused")
        probe = f"RETRY boot={A} seq=1 waited_us=59998000"
        result = self.alter("02.txt", send, "\n".join((refused, probe, send)))
        self.assertEqual(result["boots"][1]["sends"]["refused"], 1)
        for bad in ("", probe.replace("seq=1", "seq=2"), probe.replace(A, B),
                    probe.replace("59998000", "5990000"), probe + "\n" + probe):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.alter("02.txt", send, "\n".join(filter(None, (refused, bad, send))))
        with self.assertRaisesRegex(ValueError, "unexpected repair"):
            self.alter("02.txt", send, probe + "\n" + send)

    def test_blocked_head_needs_a_new_link_or_probe(self):
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.alter("01.txt", "result=transport", "result=certificate")
        (self.folder / "01.txt").write_text((self.folder / "01.txt").read_text() + DOWN + "\nWIFI lease\n")
        self.assertEqual(replay(self.folder)["receiver"]["needs_interrupted_send"], [[A, 1]])

    def test_store_cannot_print_two_saves_ahead_of_sampler(self):
        # The fixture already has one STORE before its own ROOM row.
        lines = FILES["01.txt"].splitlines()
        ordered = [s for s in lines if not s.startswith("ROOM seq=")]
        ordered += [s for s in lines if s.startswith("ROOM seq=")]
        (self.folder / "01.txt").write_text("\n".join(ordered) + "\n")
        with self.assertRaisesRegex(ValueError, "unexpected append"):
            replay(self.folder)

    def test_warning_policy(self):
        high = FILES["01.txt"].replace("limit=900 streak=0", "limit=500 streak=1").splitlines()
        pos = next(i for i, row in enumerate(high) if row.startswith("ROOM seq=2"))
        (self.folder / "01.txt").write_text("\n".join(high))
        with self.assertRaisesRegex(ValueError, "wrong warning"):
            replay(self.folder)
        high[pos] = high[pos].replace("streak=1", "streak=2")
        (self.folder / "01.txt").write_text("\n".join(high))
        self.assertEqual(replay(self.folder)["readings"], 3)

    def test_refusals_are_per_identity(self):
        root = Path(__file__).parent / "results/refused"
        boots = replay(root)["boots"]
        lines = (root / "server.txt").read_text().splitlines()
        check_refusals(boots, lines)
        first = lines[0]
        self.assertIn("seq=1 effect=busy", first)
        with self.assertRaisesRegex(ValueError, "per identity"):
            check_refusals(boots, [first] * 12 + [line for line in lines if "effect=busy" not in line])
        with self.assertRaisesRegex(ValueError, "after commit"):
            check_refusals(boots, [lines[1], lines[0], *lines[2:]])

    def test_reset_between_ack_and_release(self):
        result = self.alter("01.txt", "result=transport", "result=ack")
        self.assertEqual(result["released"], 3)
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.alter("server.txt", f"ARCHIVE boot={A} seq=1 effect=repeat\n", "")
        with self.assertRaisesRegex(ValueError, "without matching ACK"):
            self.alter("02.txt", f"SEND boot={A} seq=1 result=ack {COST}\n", "")

    def test_bad_evidence(self):
        cases = [
            ("01.txt", "TIME OK", ""), ("01.txt", SETUP, "TIME OK\nROOM HTTP status=0 port=80\nWIFI source=ok"),
            ("01.txt", SETUP, "TIME OK\nWIFI lease\nWIFI source=ok"),
            ("01.txt", "WIFI source=ok\n", ""), ("02.txt", "TIME OK", "TIME OK\nTIME OK"),
            ("01.txt", "WIFI source=ok", "WIFI source=ok\n" + DOWN),
            ("01.txt", "stack=3000", "stack=0"), ("01.txt", "minimum=200000", "minimum=0"),
            ("01.txt", COST, "us=0 stack=2048"), ("01.txt", COST, "us=123 stack=0"),
            ("02.txt", COST, "us=0 stack=2048"), ("02.txt", COST, "us=123 stack=0"),
            ("01.txt", "rev=1", "rev=0"), ("01.txt", "limit=900", "limit=99999"),
            ("01.txt", "limit=900", "limit=1000"), ("01.txt", "streak=0", "streak=2"),
            ("01.txt", reading(1, 5000) + "\n", ""),
            ("01.txt", "depth=0", "depth=1"), ("02.txt", "depth=2", "depth=0"),
            ("02.txt", "capacity=3", "capacity=2"), ("01.txt", "queued", "full"),
            ("01.txt", "ms=9900", "ms=5000"), ("01.txt", "ROOM seq=2", "ROOM seq=3"),
            ("01.txt", "STORE saved", "STORE rejected"), ("01.txt", "STORE saved", "STORE error=io"),
            ("01.txt", "depth=2", "depth=1"), ("02.txt", "result=ack", "result=retired"),
            ("02.txt", f"SEND boot={A} seq=1", f"SEND boot={B} seq=1"),
            ("02.txt", "WIFI lease", f"SEND boot={A} seq=2 result=transport {COST}"),
            ("02.txt", f"STORE saved boot={B}",
             f"SEND boot={A} seq=1 result=transport {COST}\nSTORE saved boot={B}"),
            ("02.txt", f"released boot={A} seq=1", f"released boot={A} seq=2"),
            ("02.txt", f"STORE released boot={B} seq=1 depth=0 {COST}\n", ""),
            ("02.txt", "WIFI lease", FILES["01.txt"].splitlines()[0]),
            ("readings.csv", f"{A},1,5000,500,-125,17000\n", f"{A},1,5000,500,-125,17000\n" * 2),
            ("readings.csv", "-125", "125"), ("readings.csv", "5050", "5000"),
            ("readings.csv", f"{A},2", f"{A},1"), ("readings.csv", f"{B},1,5050,500,-125,17000\n", ""),
            ("server.txt", "effect=stored", "effect=repeat"), ("server.txt", "effect=busy", "effect=stored"),
            ("server.txt", "effect=repeat", "effect=stored"),
            ("server.txt", f"ARCHIVE boot={A} seq=2 effect=busy\n", ""),
            ("server.txt", f"ARCHIVE boot={B} seq=1 effect=stored", f"ARCHIVE boot={A} seq=1 effect=repeat")
        ]
        for line in ["Guru Meditation Error", "SAMPLER step=read error=-1", "E (...) spi_flash: corruption",
                     "BLE reset reason=531", "WIFI source=invalid", "TIME invalid", "rst:0x01"]:
            cases.append(("01.txt", "TIME OK", "TIME OK\n" + line))
        for name, old, new in cases:
            with self.subTest(name=name, old=old, new=new), self.assertRaises(ValueError):
                self.alter(name, old, new)
            (self.folder / name).write_text(FILES[name])

    def test_expected_pins_each_input(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("replay.py")), str(self.folder)]
        summary = subprocess.check_output([*cmd, "--show"], text=True)
        (self.folder / "expected.json").write_text(summary)
        self.assertIn("releases=3", subprocess.check_output(cmd, text=True))
        original = json.loads(summary)
        for name, text in FILES.items():
            # Swapping the final line ending leaves every observation intact.
            (self.folder / name).write_bytes(text.rstrip("\n").encode())
            observed = replay(self.folder)
            self.assertNotEqual(observed["capture_sha256"], original["capture_sha256"])
            observed["capture_sha256"] = original["capture_sha256"]
            self.assertEqual(observed, original)
            (self.folder / name).write_text(text)
        self.alter("02.txt", "us=123", "us=122")
        run = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("capture or results changed", run.stderr)


if __name__ == "__main__":
    unittest.main()
