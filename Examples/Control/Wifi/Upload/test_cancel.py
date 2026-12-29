"""Offline check of the source-clear fixture, including forbidden transmissions."""
from contextlib import redirect_stdout
from io import StringIO
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

from cancel_peer import CancelSamples
from test_server import Request


class Abandoned(Request):
    def end_headers(self):
        raise BrokenPipeError  # The delayed response lost its client.


def test():
    state = SimpleNamespace(samples=CancelSamples(), lock=Lock(), done=Event(), failures=0)
    log = StringIO()

    def during_delay(seconds):
        assert seconds == 6 and not state.lock.locked()
        assert state.samples.values == {1: b"1 501\n", 2: b"2 502\n"}
        assert log.getvalue().endswith("PUT seq=2 ppm=502 effect=new status=200 bytes=6 delay_s=6\n")

    with patch("serve.sleep", during_delay), redirect_stdout(log):
        for seq in (1, 2, 4, 5):
            assert not state.done.is_set()
            request = f"PUT /samples/{seq} HTTP/1.0\r\nContent-Length: 6\r\n\r\n{seq} {500+seq}\n"
            if seq == 2:
                lost = Abandoned(request.encode(), None, state)
                assert not lost.reply
                continue
            response = Request(request.encode(), None, state).reply
            assert response.startswith(b"HTTP/1.0 200 ")
            assert response.endswith(f"\r\n\r\nACK {seq}\n".encode())
    assert not state.failures and state.done.is_set() and state.samples.complete()
    assert state.samples.duplicates == 0 and len(state.samples.values) == 4
    assert log.getvalue().splitlines() == [
        "PUT seq=1 ppm=501 effect=new status=200 bytes=6 delay_s=0",
        "PUT seq=2 ppm=502 effect=new status=200 bytes=6 delay_s=6",
        "PUT seq=4 ppm=504 effect=new status=200 bytes=6 delay_s=0",
        "PUT seq=5 ppm=505 effect=new status=200 bytes=6 delay_s=0",
    ]
    for wrong in ((1, 2, 2, 4, 5), (1, 2, 3, 4, 5), (1, 2, 5), (1, 4, 2, 5)):
        samples = CancelSamples()
        for seq in wrong:
            samples.put(seq, f"{seq} {500+seq}\n".encode())
        assert not samples.complete()
    print("Upload cancellation peer passed. Stored 2 before delay. A retry of 2 or an upload of 3 fails the trial.")


if __name__ == "__main__":
    test()
