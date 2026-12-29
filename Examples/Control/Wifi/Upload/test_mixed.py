"""Exercise the shared HTTP handler with sample bodies and no network or keys."""
from contextlib import redirect_stdout
from io import StringIO
from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

from serve_mixed import SensorSamples
from test_server import Request


def test():
    state = SimpleNamespace(samples=SensorSamples(), done=Event(), lock=Lock(), failures=0)
    log = StringIO()
    ppm = {1: 481, 2: 492, 3: 492, 4: 507, 5: 516}

    def put(seq, status=200):
        payload = f"{seq} {ppm[seq]}\n".encode()
        header = f"PUT /samples/{seq} HTTP/1.0\r\nContent-Length: {len(payload)}\r\n\r\n"
        response = Request(header.encode() + payload, None, state).reply
        assert response.startswith(f"HTTP/1.0 {status} ".encode())
        reply = response.split(b"\r\n\r\n", 1)[1]
        if status == 503:
            assert reply == b"BUSY\n"
        elif seq == 4:
            assert len(reply) == 128
        else:
            assert reply == f"ACK {seq}\n".encode()

    def during_delay(seconds):
        assert seconds == 6 and not state.lock.locked()
        assert state.samples.order == [1, 2, 2, 3] and 3 in state.samples.values
        put(3)

    def reject(seq, body):
        try:
            state.samples.put(seq, body)
        except ValueError:
            return
        raise AssertionError("accepted a changed or malformed reading")

    with patch("serve.sleep", during_delay), redirect_stdout(log):
        put(1)
        put(2, 503)
        assert 2 not in state.samples.values
        reject(2, b"2 491\n")
        put(2)
        put(3)
        reject(3, b"3 493\n")
        put(4)
        assert not state.done.is_set()
        put(5)
    assert state.done.is_set() and state.samples.order == [1, 2, 2, 3, 3, 4, 5]
    assert not state.failures and state.samples.observed == ppm
    assert state.samples.complete() and state.samples.duplicates == 1
    assert state.samples.values == {seq: f"{seq} {value}\n".encode() for seq, value in ppm.items()}
    assert log.getvalue().splitlines() == [
        "PUT seq=1 ppm=481 effect=new status=200 bytes=6 delay_s=0",
        "PUT seq=2 ppm=492 effect=busy status=503 bytes=5 delay_s=0",
        "PUT seq=2 ppm=492 effect=new status=200 bytes=6 delay_s=0",
        "PUT seq=3 ppm=492 effect=new status=200 bytes=6 delay_s=6",
        "PUT seq=3 ppm=492 effect=repeat status=200 bytes=6 delay_s=0",
        "PUT seq=4 ppm=507 effect=new status=200 bytes=128 delay_s=0",
        "PUT seq=5 ppm=516 effect=new status=200 bytes=6 delay_s=0",
    ]
    # A changed retry must fail visibly even if the good attempts already fit the plan.
    changed = b"PUT /samples/3 HTTP/1.0\r\nContent-Length: 6\r\n\r\n3 493\n"
    with redirect_stdout(log):
        assert Request(changed, None, state).reply.startswith(b"HTTP/1.0 400 ")
    assert state.failures == 1 and state.samples.observed == ppm
    assert log.getvalue().endswith("HTTP invalid_request\n")
    state.samples = SensorSamples()
    for payload in (b"2 555\n", b"1 0\n", b"1 65536\n", b"1 01\n", b"1 1", b"1 1\n\n"):
        reject(1, payload)
    reject(6, b"6 1\n")
    assert not state.samples.values and not state.samples.observed
    state.samples.put(1, b"1 65535\n")
    print("Upload peer checks passed. Same ppm across retries, oversized reply and final ACK.")


if __name__ == "__main__":
    test()
