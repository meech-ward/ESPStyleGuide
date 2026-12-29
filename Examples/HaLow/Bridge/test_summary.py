"""Check pooled measurements and failure handling using local pair fixtures."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from replay import ISOLATED
from summary import summarize
from test_pair import ECHOES, REPLIES, TCP


def capture(udp=37, tcp=42, start=1, sender=1048576, receiver=1000):
    times = iter(range(start, start + 20))
    rows = re.sub(r"elapsed_us=\d+", lambda _: f"elapsed_us={next(times)}", REPLIES)
    datagrams = (rows + ECHOES).replace("run=37 ", f"run={udp} ")
    transfer = TCP.format("station").replace("us=1000 ", f"us={sender} ")
    transfer += TCP.format("ap").replace("us=1000 ", f"us={receiver} ")
    return datagrams + transfer.replace("run=42 ", f"run={tcp} ")


class Summary(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def save(self, name, text):
        path = self.root / name
        path.write_bytes(text.encode("ascii"))
        return path

    def test_measurements(self):
        # A run ID may occur in both protocols. The AP clock never sets the sender rate.
        first = self.save("a", capture())
        second = self.save("b", capture(udp=42, tcp=37, start=21, sender=524288))
        self.assertEqual(summarize([second, first], 2),
                         "Pairs 2\nUDP 40 replies, RTT median 20.5 us, p95 38 us, max 40 us\n"
                         "TCP 524288 payload bytes, sender application Mbit/s "
                         "min 2.000000, median 3.000000, max 4.000000")
        self.assertIn("p95 19 us, max 20 us", summarize([first]))

    def test_group(self):
        first = self.save("a", capture())
        second = self.save("b", capture(udp=38, tcp=43))
        self.assertRaises(ValueError, summarize, [])
        self.assertRaises(ValueError, summarize, [first], 2)
        self.assertRaises(ValueError, summarize, [first, second], 1)
        self.assertRaises(ValueError, summarize, [first, first])
        for protocol, text in (("UDP", capture(tcp=43)), ("TCP", capture(udp=38))):
            with self.assertRaisesRegex(ValueError, f"Duplicate {protocol} run"):
                summarize([first, self.save("duplicate", text)])

    def test_reject_bad_capture(self):
        first = self.save("a", capture(udp=38, tcp=43))
        text = capture()
        for index, bad in enumerate((
            "", text + text, ISOLATED + text + ISOLATED, text + "\n", text[:-1],
            text.replace("UDP ECHO run=37 seq=1\n", "", 1),
            text.replace("elapsed_us=1 ", "elapsed_us=750000 ", 1),
            text.replace("matched=20", "matched=19"),
            text.replace("role=ap run=42", "role=ap run=43"),
            text.replace("bytes=262144", "bytes=262143", 1),
            capture(sender=0), capture(receiver=0),
        )):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "bad.txt"):
                summarize([first, self.save("bad.txt", bad)])


if __name__ == "__main__":
    unittest.main()
