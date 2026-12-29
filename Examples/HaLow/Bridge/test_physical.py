"""Check both endpoints and control records for the physical bridge experiment."""
import json
import re
import unittest

from replay import ISOLATED
from run_pair import check_tcp, check_udp
from summary import summarize
from verify_outage import ARCHIVE, CONNECTED, IMAGE, PROFILES, prompts


def read(stem):
    return (ARCHIVE / f"{stem}.txt").read_bytes().decode("ascii")


class Physical(unittest.TestCase):
    def test_batches(self):
        paths = [ARCHIVE / f"link{i:02}.txt" for i in range(1, 21)]
        self.assertIn("UDP 400 replies, RTT median 3961.5 us, p95 7914 us, max 28952 us", summarize(paths))
        self.assertIn("median 4.683194", summarize(paths[::2]))
        self.assertIn("median 4.720657", summarize(paths[1::2]))
        self.assertIn("TCP 5242880 payload bytes", summarize(paths))
        self.assertIn("median 4.711343", summarize(paths))
        recovery = [ARCHIVE / f"rejoin{i:02}.txt" for i in range(1, 7)]
        self.assertIn("UDP 120 replies", summarize(recovery))
        fresh = [ARCHIVE / f"recover{test}.txt" for test in ("udp", "tcp", "expire")]
        fresh.extend(ARCHIVE / f"recover{name}.txt" for name in ("inject", "again", "hold"))
        fresh.extend([ARCHIVE / "afterlast.txt", ARCHIVE / "lastreverse.txt"])
        summarize(paths + recovery + fresh, 34)

    def test_endurance(self):
        paths = [ARCHIVE.parent / "endurance" / f"soak{i:02}.txt" for i in range(1, 61)]
        totals = summarize(paths, 60)
        self.assertIn("UDP 1200 replies, RTT median 4074.5 us, p95 8051 us, max 39590 us", totals)
        self.assertIn("TCP 15728640 payload bytes", totals)
        self.assertIn("median 4.722826", totals)
        self.assertIn("median 4.718730", summarize(paths[::2]))
        self.assertIn("median 4.735815", summarize(paths[1::2]))

    def test_timed_isolation(self):
        self.assertEqual(read("lastcut"), ISOLATED)
        usb = prompts(json.loads(IMAGE.read_bytes())["elf"])
        self.assertEqual(read("lastcut-usb"), usb + PROFILES + CONNECTED +
            "traffic begin lead_seconds=4\nwithdrawing AP\npair disconnected\noffline begin seconds=32\n" +
            usb + "pair disconnected\noffline end us=33666364\n" + CONNECTED + PROFILES + usb + "pair idle\n")
        events = [row.split(maxsplit=1) for row in read("lastcut-events").splitlines()]
        messages = [m for _, m in events]
        self.assertEqual(messages, [CONNECTED.strip(), "traffic begin lead_seconds=4", "withdrawing AP",
                         "pair disconnected", "offline begin seconds=32", "starting isolated check",
                         "isolation status=0", "pair disconnected", "offline end us=33666364", CONNECTED.strip(),
                         "pair idle", "control finished status=0"])
        times = [float(t) for t, _ in events]
        self.assertEqual(times, sorted(times))
        self.assertTrue(0 < times[6] - times[5] < 32 <= times[7] - times[4])

    def test_udp(self):
        sender, receiver = read("baseline-udp").split("UDP READY\n")
        check_udp("UDP READY\n" + receiver, sender, count=60)
        sender, receiver = read("udpcut").split("UDP READY\n")
        rows = sender.splitlines()
        self.assertEqual(len(rows), 62)
        run = 3478116930
        self.assertEqual(rows[0], f"UDP START run={run} count=60 timeout_ms=750 gap_ms=100")
        echoes = []
        for seq, row in enumerate(rows[1:-1], 1):
            loss = 28 <= seq <= 35
            state = "timeout" if loss else "ok"
            reply = re.fullmatch(rf"UDP REPLY run={run} seq={seq} state={state} elapsed_us=([0-9]+) "
                                 r"ignored=0 error=0", row)
            self.assertIsNotNone(reply)
            self.assertEqual(int(reply[1]) >= 750000, loss)
            if not loss:
                echoes.append(f"UDP ECHO run={run} seq={seq}\n")
        self.assertEqual(rows[-1], f"UDP END run={run} sent=60 matched=52 lost=8 ignored=0 errors=0 error=0")
        self.assertEqual(receiver, "".join(echoes) + "Bridge trial failed: udp sender failed\n")

    def test_control(self):
        usb = prompts(json.loads(IMAGE.read_bytes())["elf"])
        for name, hold, status in (("udpcut", 3, 1), ("tcpcut", 2, 0), ("tcphold", 32, 1)):
            with self.subTest(name=name):
                control = read(name + "-usb")
                connected = r"pair connected freq=(?:9080|9160|9240)\n"
                result = re.fullmatch(usb + PROFILES + connected + "traffic begin lead_seconds=4\n"
                    f"withdrawing AP\npair disconnected\noffline begin seconds={hold}\n" + usb +
                    r"pair disconnected\noffline end us=([0-9]+)\n" + connected + PROFILES + usb +
                    "pair idle\n", control)
                self.assertIsNotNone(result)
                self.assertGreaterEqual(int(result[1]), hold * 1_000_000)
                events = read(name + "-events").splitlines()
                times, messages = zip(*(row.split(maxsplit=1) for row in events))
                self.assertEqual(sorted(map(float, times)), list(map(float, times)))
                self.assertEqual(messages[-1], "control finished status=0")
                probe = f"probe finished status={status}"
                self.assertEqual(messages.count(probe), 1)
                self.assertEqual([m for m in messages[:-1] if m != probe],
                                 [row for row in control.splitlines() if not row.startswith(("sta ", "ap "))])

    def test_failed_cleanup_and_injected_recovery(self):
        usb = prompts(json.loads(IMAGE.read_bytes())["elf"])
        ap = usb.splitlines(keepends=True)[0]
        prefix = usb + PROFILES + CONNECTED
        for name in ("tcpexpire", "tcpagain"):
            self.assertEqual(read(name + "-usb"), prefix +
                "traffic begin lead_seconds=4\nwithdrawing AP\npair disconnected\noffline begin seconds=32\n" + ap + usb)
            events = [line.split(maxsplit=1)[1] for line in read(name + "-events").splitlines()]
            self.assertEqual(events, [CONNECTED.strip(), "traffic begin lead_seconds=4", "withdrawing AP",
                                      "pair disconnected", "offline begin seconds=32", "probe finished status=1",
                                      "control finished status=1"])
        self.assertEqual(read("resume-expire"), prefix + PROFILES + usb + "pair idle\n")
        self.assertEqual(read("injection"), prefix + "pair disconnected\noffline begin seconds=3\n" +
            ap + "injected station prompt failure\n" + ap + usb + "control failed as expected\n")

    def test_tcp_deadline(self):
        for name in ("baseline-tcp", "tcpcut", "newtcp", "newagain", "newhold"):
            sender, receiver = read(name).splitlines(keepends=True)
            check_tcp(receiver, sender, size=4194304)
        self.assertIn("elapsed_us=7637620 ", read("baseline-tcp").splitlines()[0])
        self.assertIn("elapsed_us=20519866 ", read("tcpcut").splitlines()[0])
        for name, run, sent, verified in [
                ("tcpexpire", 3142340845, 1385736, 990432),
                ("tcpagain", 3227662195, 2241504, 1653616),
                ("tcphold", 1458685660, 1681128, 1326368)]:
            sender, receiver, failure = read(name).splitlines()
            for line, role, count in [(sender, "station", sent), (receiver, "ap", verified)]:
                end = re.fullmatch(rf"TCP END role={role} run={run} bytes={count} expected=4194304 "
                                   r"elapsed_us=([0-9]+) error=110", line)
                self.assertIsNotNone(end)
                self.assertTrue(29_000_000 <= int(end[1]) <= 31_000_000)
            self.assertEqual(failure, "Bridge trial failed: tcp sender failed")


if __name__ == "__main__":
    unittest.main()
