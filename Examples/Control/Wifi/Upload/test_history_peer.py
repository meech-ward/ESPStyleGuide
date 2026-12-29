"""Check all twelve HTTP replies in memory, including the two-digit sequences."""
from contextlib import redirect_stdout
from io import StringIO
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

from history_peer import HistorySamples
from test_server import Request


def test():
    state = SimpleNamespace(samples=HistorySamples(), lock=Lock(), done=Event(), failures=0)
    log = StringIO()
    lines = []
    with patch("serve.sleep", side_effect=AssertionError("unexpected delay")), redirect_stdout(log):
        for seq in range(1, 13):
            assert not state.done.is_set()
            ppm = 995 + seq
            body = f"{seq} {ppm}\n".encode()
            header = f"PUT /samples/{seq} HTTP/1.0\r\nContent-Length: {len(body)}\r\n\r\n"
            response = Request(header.encode() + body, None, state).reply
            headers, reply = response.split(b"\r\n\r\n")
            assert headers.startswith(b"HTTP/1.0 200 ") and reply == f"ACK {seq}\n".encode()
            assert f"Content-Length: {len(reply)}".encode() in headers.split(b"\r\n")
            lines.append(f"PUT seq={seq} ppm={ppm} effect=new status=200 bytes={len(reply)} delay_s=0")
    assert not state.failures and state.done.is_set() and state.samples.complete()
    assert len(state.samples.values) == 12 and state.samples.duplicates == 0
    assert log.getvalue().splitlines() == lines
    for seq, body in ((13, b"13 510\n"), (1, b"01 510\n"), (11, b"1 510\n")):
        try:
            HistorySamples().put(seq, body)
        except ValueError:
            continue
        raise AssertionError("accepted an out-of-range or mismatched sequence")
    for middle in ((), (10, 10), (11, 10)):
        samples = HistorySamples()
        for seq in (*range(1, 10), *middle, 11, 12):
            samples.put(seq, f"{seq} 500\n".encode())
        assert not samples.complete()
    print("Upload history peer passed. Twelve ordered requests and ACKs, no delay or retry.")


if __name__ == "__main__":
    test()
