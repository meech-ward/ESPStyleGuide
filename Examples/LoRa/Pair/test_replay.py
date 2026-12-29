import unittest

from replay import verify_check, verify_pair


C6 = "ab" * 32
S3 = "cd" * 32
TX = f"PAIR ready chip=esp32c6 hz=907800000 dbm=-9 elf={C6}"
RX = f"PAIR ready chip=esp32s3 hz=907800000 dbm=-9 elf={S3}"
END = "PAIR end stack=2048"
CHECK = [TX, "PAIR check ms=307 packet=0", END]
SEND = [TX, "PAIR begin SEND 00aabbee"]
LISTEN = [RX, "PAIR begin LISTEN 00aabbee"]
ACKS = [f"PAIR ack seq={i} try=1 ms=111 rssi=-58 snr=9" for i in range(1, 9)]
READS = [f"PAIR deliver seq={i} reply=1 rssi=-59 snr=10" for i in range(1, 9)]
NORMAL = (
    SEND + ACKS + ["PAIR confirmed total=8 sent=8", END],
    LISTEN + READS + ["PAIR received total=8 repeats=0 replies=8 ignored=0", END],
)
DROP = (
    SEND + ACKS[:-1] + ["PAIR missed seq=8 try=1 ms=383",
                        "PAIR ack seq=8 try=2 ms=110 rssi=-60 snr=-1",
                        "PAIR confirmed total=8 sent=9", END],
    [RX, "PAIR begin DROP 00aabbee"] + READS[:-1] + [
        "PAIR deliver seq=8 reply=0 rssi=-58 snr=10",
        "PAIR repeat seq=8 reply=1 rssi=-61 snr=8",
        "PAIR received total=8 repeats=1 replies=8 ignored=0", END],
)
MISMATCH = (
    SEND + [f"PAIR missed seq=1 try={i} ms=387" for i in (1, 2, 3)]
    + ["PAIR unconfirmed seq=1 sent=3", END],
    [RX, "PAIR begin LISTEN 00aabbef", "PAIR received total=0 repeats=0 replies=0 ignored=3", END],
)
CASES = {"normal": NORMAL, "drop": DROP, "mismatch": MISMATCH}


class Replay(unittest.TestCase):
    def test_check(self):
        verify_check(CHECK, "esp32c6", C6)
        verify_check([RX, *CHECK[1:]], "esp32s3", S3)
        for chip, elf in (("esp32s3", C6), ("esp32c6", C6[:-1]), ("esp32c6", S3)):
            with self.assertRaises(ValueError):
                verify_check(CHECK, chip, elf)
        for before, after in (("780", "790"), ("-9", "-8"), ("packet=0", "packet=1"),
                              ("307", "10"), ("307", "800"), ("2048", "4097"), ("2048", "0")):
            with self.assertRaises(ValueError):
                verify_check([s.replace(before, after) for s in CHECK], "esp32c6", C6)
        for broken in (CHECK[:-1], CHECK + [END], [TX] + CHECK, CHECK[1:]):
            with self.assertRaises(ValueError):
                verify_check(broken, "esp32c6", C6)

    def test_interruption_requires_new_listener_boot_and_retry_budget(self):
        prefix = LISTEN + READS[:2]
        reboot = [RX, *CHECK[1:]]
        for stop in range(3, 9):
            tx = SEND + ACKS[:stop - 1] + [
                f"PAIR missed seq={stop} try={i} ms=390" for i in (1, 2, 3)
            ] + [f"PAIR unconfirmed seq={stop} sent={stop + 2}", END]
            verify_pair("interrupt", tx, prefix, C6, S3, reboot)
            for bad in (None, CHECK, reboot[:-1], reboot + [END]):
                with self.assertRaises(ValueError):
                    verify_pair("interrupt", tx, prefix, C6, S3, bad)
            for lines in (tx, prefix):
                for i in range(len(lines)):
                    broken = lines[:i] + lines[i + 1:]
                    pair = (broken, prefix) if lines is tx else (tx, broken)
                    with self.assertRaises(ValueError):
                        verify_pair("interrupt", *pair, C6, S3, reboot)
        with self.assertRaises(ValueError):
            verify_pair("normal", *NORMAL, C6, S3, reboot)

    def test_modes_and_boards(self):
        for mode, (tx, rx) in CASES.items():
            verify_pair(mode, tx, rx, C6, S3)
            verify_pair(mode, [RX, *tx[1:]], [TX, *rx[1:]], S3, C6)
            for other in CASES.keys() - {mode}:
                with self.assertRaises(ValueError):
                    verify_pair(other, tx, rx, C6, S3)
            with self.assertRaises(ValueError):
                verify_pair(mode, tx, rx, S3, C6)
            with self.assertRaises(ValueError):
                verify_pair(mode, tx, [RX.replace("esp32s3", "esp32c6"), *rx[1:]], C6, S3)

    def test_each_row_required_once_in_order(self):
        for mode, pair in CASES.items():
            for side, lines in enumerate(pair):
                broken = list(pair)
                for i, line in enumerate(lines):
                    for edit in ([], [line, line], ["PAIR failed stage=tx-irq sdk=1 cleanup=0"]):
                        broken[side] = lines[:i] + edit + lines[i + 1:]
                        with self.subTest(mode=mode, side=side, line=i), self.assertRaises(ValueError):
                            verify_pair(mode, *broken, C6, S3)
                    if i:
                        broken[side] = lines[:i - 1] + [line, lines[i - 1]] + lines[i + 1:]
                        with self.assertRaises(ValueError):
                            verify_pair(mode, *broken, C6, S3)

    def test_changed_observations(self):
        for mode, side, before, after in (
            ("normal", 1, "aabbee", "aabbaa"), ("normal", 0, "seq=1", "seq=2"),
            ("normal", 1, "seq=1", "seq=2"), ("normal", 0, "try=1", "try=2"),
            ("normal", 0, "ms=111", "ms=0"), ("normal", 1, "snr=10", "snr=-33"),
            ("normal", 0, "-58", "-129"), ("drop", 1, "reply=0", "reply=1"),
            ("drop", 1, "repeat seq", "deliver seq"), ("drop", 1, "repeats=1", "repeats=0"),
            ("drop", 0, "383", "180"), ("drop", 0, "sent=9", "sent=8"),
            ("mismatch", 1, "aabbef", "aabbee"), ("mismatch", 1, "ignored=3", "ignored=2"),
            ("mismatch", 0, "unconfirmed", "confirmed"), ("mismatch", 0, "try=3", "try=2"),
            ("mismatch", 0, "00aabbee", "00000000"), ("mismatch", 1, "aabbef", "AABBEF"),
        ):
            broken = list(CASES[mode])
            broken[side] = [line.replace(before, after) for line in broken[side]]
            with self.subTest(mode=mode, side=side, edit=before), self.assertRaises(ValueError):
                verify_pair(mode, *broken, C6, S3)


if __name__ == "__main__":
    unittest.main()
