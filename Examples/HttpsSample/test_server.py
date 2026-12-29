"""Test the server's duplicate policy in memory without keys or sockets."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

from serve import DELAY, Handler, Samples


class Request(Handler):
    def setup(self):
        self.rfile = BytesIO(self.request)
        self.wfile = BytesIO()

    def finish(self):
        self.reply = self.wfile.getvalue()
        super().finish()


def retry_while_delayed():
    # Run the actual HTTP handler twice, before the first response is sent.
    server = SimpleNamespace(lock=Lock(), samples=Samples())
    put = b"PUT /samples/3 HTTP/1.0\r\nContent-Length: 6\r\n\r\n3 403\n"
    log = StringIO()

    def repeat(seconds):
        assert seconds == 6 and not server.lock.locked()
        assert server.samples.order == [3] and server.samples.values == {3: b"3 403\n"}
        retry = Request(put, None, server)
        assert retry.reply.startswith(b"HTTP/1.0 200 ")
        assert retry.reply.endswith(b"\r\n\r\nACK 3\n")

    with patch("serve.sleep", repeat), redirect_stdout(log):
        first = Request(put, None, server)
    assert first.reply.endswith(b"\r\n\r\nACK 3\n")
    assert server.samples.order == [3, 3] and len(server.samples.values) == 1
    assert log.getvalue().splitlines() == ["PUT seq=3 effect=new status=200 bytes=6 delay_s=6",
                                          "PUT seq=3 effect=repeat status=200 bytes=6 delay_s=0"]


def test():
    retry_while_delayed()
    samples = Samples()
    for seq, effect, code, delay in [(1, "new", 200, 0), (2, "busy", 503, 0),
                                     (2, "new", 200, 0), (3, "new", 200, DELAY),
                                     (3, "repeat", 200, 0), (4, "new", 200, 0), (5, "new", 200, 0)]:
        fields, actual, status, reply, wait = samples.put(seq, f"{seq} {400+seq}\n".encode())
        assert fields == f"seq={seq}"
        assert (actual, status, wait) == (effect, code, delay)
        assert len(samples.values) == seq - int(effect == "busy")
        if seq == 4:
            assert len(reply) > 16
        elif code == 200:
            assert reply == f"ACK {seq}\n".encode()
    assert samples.complete() and samples.duplicates == 1
    before = dict(samples.values)
    for seq, body in ((3, b"3 404\n"), (0, b"0 400\n"), (5, b""), (6, b"6 406\n")):
        try:
            samples.put(seq, body)
        except ValueError:
            continue
        raise AssertionError("accepted invalid sample")
    assert samples.values == before and len(before) == 5
    print("HTTPS peer policy passed. Seven requests, five stored effects, one duplicate.")


if __name__ == "__main__":
    test()
