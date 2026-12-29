"""Exercise both firmware roles over loopback, plus an independent wire fixture."""

from concurrent.futures import ThreadPoolExecutor
import errno
import math
import socket
import struct
import subprocess
import sys
import time
import zlib

if not __debug__:
    raise SystemExit("Enable Python assertions for the wire tests")

LOCAL = "127.0.0.1"
RUN = 0x01020304
HELLO = struct.pack(">4sIII", b"AV01", RUN, 5, 500)
TONE = struct.pack("<320h", *(round(8192 * math.sin(i * math.tau / 32)) for i in range(320)))
JPEG = b"\xff\xd8B\xff\xd9"


def packet(tag, seq, payload, crc=0):
    return struct.pack(">4sIII", tag, seq, len(payload), zlib.crc32(payload, crc)) + payload


FIRST = packet(b"AUD1", 0, TONE)
PICTURE = packet(b"JPG1", 0, JPEG, zlib.crc32(TONE))


def complete_trial():
    second_tone = struct.pack("<320h", *(round(8192 * math.sin(i * math.tau / 16)) for i in range(320)))
    wire = bytearray(HELLO)
    crc = 0
    for seq in range(500):
        pcm = (TONE, second_tone)[seq // 50 % 2]
        wire.extend(packet(b"AUD1", seq, pcm, crc))
        crc = zlib.crc32(pcm, crc)
        if seq % 10 == 0:
            wire.extend(packet(b"JPG1", seq // 10, JPEG, crc))
            crc = zlib.crc32(JPEG, crc)
    return wire, struct.pack(">4sIII", b"ACK1", RUN, 320000 + 50 * len(JPEG), crc)


WIRE, ACK = complete_trial()


def run(mode, port, timeout=15000, fps=5):
    for _ in range(100):
        output = subprocess.check_output(
            [sys.argv[1], mode, str(port), str(timeout), str(fps)], text=True, timeout=timeout/1000 + 2)
        end, observer = output.splitlines()
        fields = dict(pair.split("=") for pair in end.split()[2:])
        del fields["role"]
        result = {key: int(value) for key, value in fields.items()}
        if result["error"] != errno.ECONNREFUSED:
            return result, observer
        time.sleep(0.005)
    raise AssertionError("Listener unavailable")


def listening():
    listener = socket.socket()
    listener.bind((LOCAL, 0))
    listener.listen()
    listener.settimeout(15)
    return listener


def unused_port():
    with listening() as listener:
        return listener.getsockname()[1]


def connect(port):
    for _ in range(100):
        try:
            return socket.create_connection((LOCAL, port), timeout=3)
        except ConnectionRefusedError:
            time.sleep(0.005)
    raise AssertionError("Listener unavailable")


def receive_bad(data, error, audio=0, video=0, stall=False):
    port = unused_port()
    ap = workers.submit(run, "receive", port, 500 if stall else 2000)
    with connect(port) as sock:
        sock.sendall(data[:7])
        sock.sendall(data[7:])
        if not stall:
            sock.shutdown(socket.SHUT_WR)
        result, observed = ap.result()
        assert result["error"] == error, result
        assert observed == f"OBSERVED audio={audio} video={video}"
        assert sock.recv(1) == b""  # Never acknowledge a valid prefix.


def send_bad(mode, error, released, reply=None):
    with listening() as listener:
        sender = workers.submit(run, mode, listener.getsockname()[1], 250 if mode == "slow" else 15000)
        with listener.accept()[0] as peer:
            peer.settimeout(15)
            with peer.makefile("rb") as source:
                assert source.read(len(HELLO)) == HELLO
                assert source.read(len(FIRST)) == FIRST
                data = source.read()
            if reply is not None:
                assert data == WIRE[len(HELLO) + len(FIRST):]
                peer.sendall(reply)
    result, observed = sender.result()
    assert result["error"] == error, result
    if released is not None:
        assert observed == f"RELEASED video={released}"
    if mode == "slow":
        assert 200000 <= result["elapsed_us"] < 1000000


def exchange():
    port = unused_port()
    ap = workers.submit(run, "receive", port)
    sender, released = run("send", port)
    receiver, observed = ap.result()
    assert released == "RELEASED video=50" and observed == "OBSERVED audio=500 video=50"
    for result in sender, receiver:
        assert result["error"] == 0 and result["run"] == RUN and result["fps"] == 5, result
        assert result["audio"] == 500 and result["video"] == 50, result
        assert result["bytes"] == 320000 + 50 * len(JPEG) and result["crc"] == sender["crc"], result
        assert 9_900_000 <= result["elapsed_us"] < 15_000_000
        assert result["audio_gap_us"] >= 19000 and result["video_gap_us"] >= 190000
        assert result["buffer_us"] >= 0


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=12) as workers:
        # The paced ten-second sessions run concurrently.
        jobs = [workers.submit(exchange),
                workers.submit(send_bad, "F", errno.EPROTO, 50, ACK[:7] + b"\x05" + ACK[8:]),
                workers.submit(send_bad, "J", errno.EPROTO, 50, ACK + b"x"),
                workers.submit(send_bad, "N", errno.ECONNRESET, 50, b"")]
        send_bad("missing", errno.ENODATA, 0)
        send_bad("oversize", errno.EMSGSIZE, 1)
        send_bad("broken", errno.EBADMSG, 1)
        send_bad("slow", errno.ETIMEDOUT, None)
        receive_bad(WIRE + b"x", errno.EPROTO, 500, 50)
        receive_bad(WIRE[:-1], errno.ECONNRESET, 499, 50)
        receive_bad(HELLO + FIRST[:-1], errno.ECONNRESET)
        receive_bad(HELLO + FIRST[:-1] + b"\0", errno.EBADMSG)
        receive_bad(HELLO + packet(b"AUD1", 0, bytes(640)), errno.EBADMSG)
        receive_bad(HELLO + FIRST + packet(b"JPG1", 0, b"bad!", zlib.crc32(TONE)), errno.EBADMSG, 1)
        receive_bad(HELLO + FIRST + struct.pack(">4sIII", b"JPG1", 0, 16385, 0), errno.EPROTO, 1)
        receive_bad(HELLO + FIRST + PICTURE + FIRST[:16], errno.EPROTO, 1, 1)
        receive_bad(HELLO + FIRST + PICTURE, errno.ETIMEDOUT, 1, 1, stall=True)
        assert run("send", unused_port(), fps=3)[0]["error"] == errno.EINVAL
        assert run("receive", unused_port(), 100)[0]["error"] == errno.ETIMEDOUT
        for job in jobs:
            job.result()
    print("HaLow media loopback checked pacing, deadlines, integrity, frame release and ACKs.")
