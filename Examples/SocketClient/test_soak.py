"""Drive the soak script with a virtual client, then edit its recording."""
from argparse import ArgumentTypeError
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from unittest.mock import patch

import soak
import replay_soak as archive
from peer import require


class Client:
    def __init__(self, session):
        self.session = session
        self.seq = 0
        self.sent = []
        self.frames = []
        self.terminal = None
        self.pending = False

    def send(self, line):
        require(not self.pending and not self.terminal, "missing acknowledgement")
        self.sent.append(line)
        self.pending = True

    def text(self):
        require(self.pending and self.sent == ["INFO"], "expected initial status")
        self.pending = False
        return f"INFO session={self.session} heap=40000 minimum=39000 largest=32000 stack=4000"

    def expect(self, answer):
        require(self.pending and not self.terminal, "unexpected answer")
        self.pending = False
        if answer == "STALE":
            require(self.sent[-1] == f"SAY {self.session-1} 4 old", "wrong old ID")
        else:
            self.seq += 1
            require(self.sent[-1] == f"SAY {self.session} {self.seq} soak" and
                    answer == f"OK {self.seq} soak", "request or response")

    def frame(self, kind, data, final=True):
        require(not self.pending and not self.terminal, "unfinished exchange")
        self.frames.append((kind, data, final))

    def receive(self):
        require(self.frames == [(1, f"SAY {self.session} 4 unfinished".encode(), False),
                                (9, b"queued", True)], "expected interleaved control frame")
        self.terminal = "partial"
        return 10, b"queued"

    def close(self):
        require(not self.pending and not self.frames and not self.terminal, "unexpected graceful close")
        self.terminal = "close"


def recording():
    clock = 0
    clients = []

    def tick():
        nonlocal clock
        clock += 2_000_000
        return clock

    def wait(seconds):
        nonlocal clock
        clock += round(seconds * 1e9)

    @contextmanager
    def accept(_, timeout):
        require(timeout == (30 if clients else 90), "accept deadline")
        wait(.25)
        client = Client(30 + len(clients))
        clients.append(client)
        yield client
        require(client.seq == 3 and client.terminal == ("partial" if len(clients) % 2 == 0 else "close"),
                "wrong traffic plan")
        require(len(client.sent) == 4 + (len(clients) in (3, 5)), "missing stale check")

    output = StringIO()
    with patch.object(soak.peer, "accept", accept), patch.object(soak, "monotonic_ns", tick), \
            patch.object(soak, "sleep", wait), redirect_stdout(output):
        soak.run(None, soak.Plan(5, 2, 2, 3, 100))
    return output.getvalue()


def reject(text):
    try:
        soak.replay(text)
    except ValueError:
        return
    raise AssertionError("accepted damaged soak recording")


def capture(name):
    peer = (archive.RESULTS / f"{name}-peer.txt").read_text()
    serial = (archive.RESULTS / f"{name}-board.txt").read_text()
    plan, elf = archive.RUNS[name][:2]
    if name == "prefix":
        reject(peer)  # A checked prefix must never pass as a completed run.
        rows = archive.prefix(peer)
        terminal = ("WS connected session=279", "WIFI source=ok")
    else:
        actual, rows = soak.records(peer)
        require(actual == plan, "capture plan")
        reject(peer[:peer.index("PASS")])
        terminal = ("# USB stop\nWIFI source=ok", "")
    archive.board_capture(name, rows, serial)
    # Exercise the C6 check independently of the file digests.
    stale = f"session=6 reason=close replies={plan.messages + 2}"
    for before, after in ((elf, "0" * 64), ("attempt=2 ", "attempt=1 "),
                          ("session=5 reason=read", "session=5 reason=close"),
                          (stale, f"session=6 reason=close replies={plan.messages + 1}"),
                          ("delay_ms=250", "delay_ms=500"), ("stack=", "stack=99999"),
                          ("Error read data(-1)", "unexpected failure"),
                          ("WS connected session=2\n", "Rebooting...\nWS connected session=2\n"),
                          (f"WS connected session={len(rows)}\n", ""), terminal):
        require(before in serial, before)
        try:
            archive.board_capture(name, rows, serial.replace(before, after, 1))
        except ValueError:
            continue
        raise AssertionError(f"accepted altered {name} board event {before}")
    # Check link consistency directly without relying on the final PASS digest.
    original = peer.splitlines()[1:len(rows) + 1]
    payload = "\n".join(original)
    for before, after in (("end=partial", "end=close"), ("stale=1", "stale=0"), ("session=2 ", "session=3 ")):
        edited = payload.replace(before, after, 1).splitlines()
        require(edited != original, before)
        try:
            soak.links(plan, edited)
        except ValueError:
            continue
        raise AssertionError(f"accepted altered {name} link {before}")


def test():
    for value in ("0.0.0.0", "224.0.0.1", "255.255.255.255"):
        try:
            soak.bind_ip(value)
        except ArgumentTypeError:
            continue
        raise AssertionError("expected a specific unicast address")
    for name in archive.RUNS:
        capture(name)
    text = recording()
    summary = soak.replay(text)
    require("replies=15 recovered=2" in summary and "measured_replies=9 " in summary and
            "median_us=2000.0 max_us=2000" in summary, summary)
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        reject("".join(lines[:index] + lines[index+1:]))
        reject("".join(lines[:index] + [line] + lines[index:]))
    for before, after in (("n=2 ", "n=4 "), ("session=33 ", "session=1 "), ("heap=40000", "heap=9000"),
                          ("minimum=39000", "minimum=38999"), ("stale=1", "stale=0"),
                          ("end=partial", "end=close"), ("rtt_us=2000,2000,", "rtt_us=2000,"),
                          ("rtt_us=2000", "rtt_us=9000000"), ("recovered=2", "recovered=3"),
                          ("rtt_us=2000", "rtt_us=1999"), ("stack=4000", "stack=1")):
        require(before in text, before)
        reject(text.replace(before, after, 1))
    print("SocketClient soak checks passed. Warmup, two interruptions, recovery and changed logs.")


if __name__ == "__main__":
    test()
