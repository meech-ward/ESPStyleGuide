"""Exercise run_pair.py without physical connections, namespaces or root privileges."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import time
import unittest

from replay import ISOLATED, check
from run_pair import check_tcp, check_udp, exchange


ECHOES = "UDP READY\n" + "".join(f"UDP ECHO run=37 seq={n}\n" for n in range(1, 21))
REPLIES = ("UDP START run=37 count=20 timeout_ms=750 gap_ms=100\n" +
           "".join(f"UDP REPLY run=37 seq={n} state=ok elapsed_us=81 ignored=0 error=0\n"
                   for n in range(1, 21)) +
           "UDP END run=37 sent=20 matched=20 lost=0 ignored=0 errors=0 error=0\n")
TCP = "TCP END role={} run=42 bytes=262144 expected=262144 elapsed_us=1000 error=0\n"


def fixture(endpoint, binary, protocol, role, network=None):
    if binary == "ss":
        print("LISTEN 0 1 192.0.2.1:42223 0.0.0.0:*")
        return
    if binary != "bridge" or network != "ethernet" or (endpoint, role) not in (
            ("ap", "listen"), ("station", "send")):
        raise SystemExit(2)
    if protocol == "udp" and role == "listen":
        print(ECHOES, end="", flush=True)
        time.sleep(10)
    elif protocol == "udp":
        print(REPLIES, end="")
    else:
        if role == "listen":
            time.sleep(.25)
        print(TCP.format(endpoint), end="")


class Pair(unittest.TestCase):
    def test_tagged_logs(self):
        results = Path(__file__).parent / "results"
        for name, case in [("before", "isolated"), ("virtual", "virtual")]:
            capture = (results / f"{name}.txt").read_bytes().decode("ascii")
            check(capture, case)
            for row in capture.splitlines(keepends=True):
                for replacement in ("", row * 2):
                    self.assertRaises(ValueError, check, capture.replace(row, replacement, 1), case)
        combined = REPLIES + ECHOES + TCP.format("station") + TCP.format("ap")
        check(combined, "pair")
        for wrong in (combined, ISOLATED + combined, combined + ISOLATED,
                      ISOLATED + combined + ISOLATED.replace("failed", "resolved")):
            self.assertRaises(ValueError, check, wrong, "virtual")
        self.assertRaises(ValueError, check, ISOLATED + combined, "pair")

    def test_runner(self):
        prefix = [sys.executable, "-B", __file__, "--fixture"]
        for protocol in ("udp", "tcp"):
            with self.subTest(protocol=protocol), redirect_stdout(io.StringIO()):
                exchange(prefix + ["ap"], prefix + ["station"], "bridge", protocol)

    def test_udp(self):
        check_udp(ECHOES, REPLIES)
        for text in (ECHOES, REPLIES):
            for line in text.splitlines(keepends=True):
                for replacement in ("", line * 2, line.replace("run=37", "run=38")):
                    if line == replacement:
                        continue
                    edited = text.replace(line, replacement)
                    if text == ECHOES:
                        self.assertRaises(ValueError, check_udp, edited, REPLIES)
                    else:
                        self.assertRaises(ValueError, check_udp, ECHOES, edited)
        for before, after in (("us=81", "us=750000"), ("state=ok", "state=timeout"),
                              ("matched=20", "matched=19"), ("seq=2 ", "seq=1 ")):
            self.assertRaises(ValueError, check_udp, ECHOES, REPLIES.replace(before, after, 1))

    def test_tcp(self):
        receiver, sender = TCP.format("ap"), TCP.format("station")
        check_tcp(receiver, sender)
        for before, after in (("run=42", "run=43"), ("262144", "262143"), ("error=0", "error=1"),
                              ("us=1000", "us=30000000")):
            self.assertRaises(ValueError, check_tcp, receiver.replace(before, after), sender)
            self.assertRaises(ValueError, check_tcp, receiver, sender.replace(before, after))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(*sys.argv[2:])
    else:
        unittest.main()
