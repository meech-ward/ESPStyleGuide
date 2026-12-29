"""A stalled worker drains its queue and delivers 5 after dropping 4."""
from contextlib import redirect_stdout
from io import StringIO
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

from stall_peer import StallSamples
from test_server import Request


def test():
    state = SimpleNamespace(samples=StallSamples(), lock=Lock(), done=Event(), failures=0)
    log = StringIO()
    expected = [1, 2, 3, 5]
    with patch("serve.sleep", side_effect=AssertionError("peer injected a delay")), redirect_stdout(log):
        for seq in expected:
            assert not state.done.is_set()
            request = f"PUT /samples/{seq} HTTP/1.0\r\nContent-Length: 6\r\n\r\n{seq} {500+seq}\n"
            reply = Request(request.encode(), None, state).reply
            assert reply.startswith(b"HTTP/1.0 200 ") and reply.endswith(f"\r\n\r\nACK {seq}\n".encode())
    assert not state.failures and state.done.is_set() and state.samples.complete()
    assert state.samples.values == {i: f"{i} {500+i}\n".encode() for i in expected}
    assert log.getvalue().splitlines() == [
        f"PUT seq={i} ppm={500+i} effect=new status=200 bytes=6 delay_s=0" for i in expected
    ]
    for wrong in ((1, 2, 3, 4, 5), (1, 2, 4, 5), (1, 2, 2, 3, 5), (1, 3, 2, 5), (1, 2, 3)):
        samples = StallSamples()
        for seq in wrong:
            samples.put(seq, f"{seq} {500+seq}\n".encode())
        assert not samples.complete()
    print("Upload stall peer passed. Only 1, 2, 3 and 5 in order, no server delay.")


if __name__ == "__main__":
    test()
