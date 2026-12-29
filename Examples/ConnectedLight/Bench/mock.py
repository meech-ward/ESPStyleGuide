"""Exercise the exact relay CLI with a fake SSH child and two local socket pairs."""
import contextlib
import io
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
import types
import unittest

import relay

SOURCE = "192.0.2.100"


def board(role, port):
    print_line = lambda row: port.sendall((row + "\r\n").encode())
    with port, port.makefile("rb") as lines:
        for raw in lines:
            line = raw.decode().strip()
            if not line:
                continue
            if role == "C6":
                if line == "SOURCE 0.0.0.0":
                    Path("paused").touch()
                    print_line("WIFI source=ok")
                elif line == "SOURCE " + SOURCE:
                    print_line("E (213) esp-tls: [sock=54] connect() error: Host is unreachable")
                    print_line("WIFI ip=192.0.2.1 mac=ff:cc:55:dd:aa:01")
                    print_line("JOIN home\tbad-secret")
                    print_line("WIFI source=ok")
                elif line == "DROP":
                    print_line("WIFI disconnected reason=8 rssi=-63")
                    print_line("WIFI drop=ESP_OK")
                else:
                    raise AssertionError("invalid command")
            else:
                if line == "HOLD aaaa0001":
                    time.sleep(.13)
                if line == "LINK aaaa0002":
                    print_line("END FAIL")
                elif line == "LINK aaaa0003":
                    print_line("rst:0xc (RTC_SW_CPU_RST),boot:0xa")
                elif line == "LINK aaaa0004":
                    print_line("E (50000) task_wdt: Task watchdog got triggered.")
                elif line == "LINK aaaa0005":
                    time.sleep(10)
                else:
                    print_line("BLE " + line)
                    port.sendall(b"END PA")
                    time.sleep(.002)
                    print_line("SS")


def deck(length, ports):
    code = sys.stdin.buffer.read(length).decode()
    # Keep the real lock, selector, command and cleanup logic. Only locate and Serial are fake.
    code = code.replace("def locate(tag):", "def locate(tag):\n    return tag\n\ndef unused_locate(tag):")
    os.environ["HOME"] = str(Path.cwd())
    (Path.home() / "esp-bench").mkdir()

    def serial(tag, baud, timeout, write_timeout, exclusive):
        assert baud == 115200 and exclusive
        assert len(list((Path.home() / "esp-bench").glob("*.lock"))) == ports
        role = {"1" * 16: "C6", "2" * 16: "S3"}[tag]
        host, device = socket.socketpair()
        threading.Thread(target=board, args=(role, device), daemon=True).start()
        stream = host.makefile("rwb", buffering=0)
        host.close()
        stream.reset_input_buffer = lambda: None
        return stream

    sys.modules["serial"] = types.SimpleNamespace(Serial=serial)
    exec(code, {"__name__": "light_relay"})


def peer(requests):
    print("PI address=" + SOURCE, flush=True)
    for line in requests:
        if line == "SLEEP":
            time.sleep(.1)
            continue
        print("USB " + line, flush=True)
        if sys.stdin.readline() != "OK\n":
            sys.exit(1)
    print("PEER DONE", flush=True)


class Test(unittest.TestCase):
    def exercise(self, requests, failure=False, timeout=20, *, solo=False):
        actual_start = relay.start
        def fake_start(args, **kw):
            if args[0] == "ssh":
                length = re.search(r"read\((\d+)\)", args[-1])[1]
                return actual_start([sys.executable, "-Bu", __file__, "deck", length, "1" if solo else "2"])
            return actual_start(args, **kw)
        with tempfile.TemporaryDirectory() as root:
            old = Path.cwd()
            original = sys.argv
            try:
                os.chdir(root)
                role = ["--c6-only"] if solo else ["--sense", "2"*16]
                sys.argv = ["relay.py", "--host", "mock", *role, "--c6", "1"*16,
                            "--timeout", str(timeout), "--source", SOURCE, "--",
                            sys.executable, "-Bu", __file__, "pi", *requests]
                relay.start = fake_start
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    if failure:
                        with self.assertRaises(relay.TrialError):
                            relay.main_relay()
                    else:
                        relay.main_relay()
                text = output.getvalue()
                self.assertTrue(Path("paused").exists(), text)
                for secret in (SOURCE, "192.0.2.1", "ff:cc", "bad-secret"):
                    self.assertNotIn(secret, text)
                if not failure:
                    self.assertIn("PI PEER DONE", text)
                    self.assertTrue(text.endswith("RELAY CLOSED\n"))
                    self.assertEqual(text.count("RELAY OK"), len(requests)-requests.count("SLEEP"))
                return text
            finally:
                os.chdir(old)
                relay.start = actual_start
                sys.argv = original

    def test_source(self):
        self.exercise(["C6 SOURCE", "C6 PAUSE", "C6 SOURCE", "C6 PAUSE"], solo=True)
        self.exercise(["C6 SOURCE", "S3 HOLD aaaa0001"], solo=True, failure=True)

    def test_main(self):
        log = self.exercise(["C6 SOURCE", "S3 LINK aaaa0001", "S3 READ 0", "S3 WRITE 1 -90 0",
                             "S3 LEAVE", "S3 CUT aaaa0001", "S3 HOLD aaaa0001", "C6 DROP",
                             "S3 WAIT", "S3 HOLD aaaa0006", "SLEEP", "S3 WAIT", "C6 PAUSE"])
        self.assertLess(log.index("WIFI drop=ESP_OK"), log.index("BLE HOLD aaaa0001"))
        self.assertLess(log.index("BLE HOLD aaaa0006"), log.rindex("USB S3 WAIT"))
        self.assertRegex(log, r"\d+ C6 E \(213\) esp-tls:")
        self.assertIn("WIFI ip=<IPv4> mac=<MAC>", log)

    def test_private_diagnostics(self):
        self.assertEqual(relay.public("wifi:<ba-add>TAHI:0x12, TALO:0xabc"), "wifi:<ba-add>TAHI:<id>, TALO:<id>")
        self.assertEqual(relay.public('/tmp/esp-fixture/peer.py'), "<bench>/peer.py")
        self.assertEqual(relay.public("JOIN test secret"), "<private>")
        self.assertNotIn("localtest", relay.public("Connection to localtest closed by remote host."))

    def test_cleanup(self):
        self.exercise(["C6 SOURCE", "S3 GONE"])

    def test_fail_closed(self):
        for bad in ("C6 UNKNOWN", "S3 WAIT", "S3 LINK aaaa0002", "S3 LINK aaaa0003",
                    "S3 LINK aaaa0004", "S3 HOLD aaaa0006", "S3 READ 101"):
            with self.subTest(bad=bad):
                self.exercise(["C6 SOURCE", bad], failure=True)

    def test_timeout(self):
        self.exercise(["C6 SOURCE", "S3 LINK aaaa0005"], failure=True, timeout=4)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        unittest.main()
    elif sys.argv[1] == "deck":
        deck(int(sys.argv[2]), int(sys.argv[3]))
    else:
        peer(sys.argv[2:])
