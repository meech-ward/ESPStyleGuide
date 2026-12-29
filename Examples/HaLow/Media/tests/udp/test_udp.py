"""Fixed application port on loopback only. Run a single copy of this test."""

import errno
import math
import socket
import struct
import subprocess
import sys
import time
import zlib

if not __debug__:
    raise SystemExit("Enable Python assertions for UDP tests")

DEST = ("127.0.0.1", 42225)
PCM = struct.pack("<320h", *(round(8192 * math.sin(i * math.tau / 32)) for i in range(320)))
JPEG = b"\xff\xd8" + bytes(1536) + b"\xff\xd9"


def packet(tag, seq, data=b"", length=0, index=0, crc=0, run=42):
    header = struct.pack(">4sIIIII", tag, run, seq, length, index, crc)
    return header + struct.pack(">I", zlib.crc32(header + data)) + data


def fragment(seq, index, flip=False):
    block = JPEG[1152 * index:1152 * (index + 1)]
    return packet(b"JPG2", seq, block, len(JPEG), index, zlib.crc32(JPEG) ^ int(flip))


def fields(line):
    pairs = dict(pair.split("=") for pair in line.split()[2:])
    return {key: int(value) for key, value in pairs.items() if key != "role"}


def run(test):
    with subprocess.Popen([sys.argv[1]], stdout=subprocess.PIPE, text=True) as receiver:
        try:
            assert receiver.stdout.readline() == "listening\n"
            time.sleep(0.1)
            result = test()
            output, _ = receiver.communicate(timeout=4)
            assert receiver.returncode == 0, output
            received = fields(output)
            assert received["error"] == 0 and received["run"] == 42, received
            for name, expected in result.items():
                assert received[name] == expected, (name, expected, received)
            return received
        finally:
            if receiver.poll() is None:
                receiver.kill()


def lost_and_late():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.connect(DEST)
        # A delayed packet arrives on a previous socket before the new peer.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stale:
            stale.sendto(packet(b"AUD2", 0, PCM, run=41), DEST)
        first = packet(b"AUD2", 14, PCM)
        # Skip the first fourteen blocks, lose the end of frame 1, deliver the
        # second fragment of frame 0 first, and submit duplicates and stale data.
        for record in (first, first, fragment(0, 1), fragment(0, 1), fragment(0, 0),
                       fragment(1, 0), fragment(2, 0), fragment(1, 1), fragment(2, 1),
                       packet(b"AUD2", 6, PCM, run=41), packet(b"END2", 0, run=41),
                       first[:-1], packet(b"AUD2", 7, bytes(640)),
                       fragment(3, 0, True), fragment(3, 1, True)):
            sock.send(record)
        time.sleep(0.32)
        sock.send(packet(b"AUD2", 15, PCM))  # Late relative to block 14
        sock.send(packet(b"END2", 0))
        sock.send(packet(b"AUD2", 40, PCM))  # Still inside the grace interval
        reply = sock.recv(256)
        report = struct.unpack(">8I", reply[28:])
        assert reply == packet(b"ACK2", 0, reply[28:])
        # Frame 0 was already 280 ms old when the first audio arrived.
        # Starting the audio clock at zero instead of 14 would hide this.
        assert report[:5] == (3, 2, 3 * 640 + 2 * len(JPEG), 1, 1), report
        assert report[5] >= 300_000 and report[7] == 3, report
        return dict(audio=3, video=2, bytes=report[2], audio_lost=497, video_lost=48,
                    audio_late=1, video_late=1, audio_gap_us=report[5], video_gap_us=report[6], bad=3)


def paced(mode="send"):
    output = subprocess.check_output([sys.argv[1], mode], text=True, timeout=18)
    sent, end = map(fields, output.splitlines())
    # A loaded host can legitimately miss a 20 ms wakeup. Check the
    # counts against both endpoints and every byte against the fixture.
    assert sent["run"] == 42 and 0 < end["audio"] <= sent["audio"] <= 500, sent
    assert 0 < end["video"] <= sent["video"] <= 50, sent
    assert sent["video"] * 5 <= sent["fragments"] <= 250, sent
    assert end["audio"] + end["audio_lost"] == 500 and end["video"] + end["video_lost"] == 50
    assert end["bytes"] == end["audio"] * 640 + end["video"] * 5371 and end["bad"] == 0, end
    assert 10_000_000 <= end.pop("elapsed_us") < 14_000_000
    return end


def missing_summary():
    # Receive real media, then deliberately withhold every summary. Silence
    # from the AP does not tell the station how many records were lost.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
        sink.bind(DEST)
        sink.settimeout(3)
        with subprocess.Popen([sys.argv[1], "send"], stdout=subprocess.PIPE, text=True) as sender:
            try:
                first = sink.recv(2048)
                assert first[:4] in (b"AUD2", b"JPG2")
                output, _ = sender.communicate(timeout=18)
                assert sender.returncode == 1 and output.startswith("UDP SENT "), output
                _, failure = output.splitlines()
                assert failure.startswith("UDP FAILED role=station "), failure
                report = fields(failure)
                assert report["run"] == 42 and report["error"] == errno.ETIMEDOUT
                assert not ({"audio_lost", "video_lost"} & report.keys())
            finally:
                if sender.poll() is None:
                    sender.kill()


if __name__ == "__main__":
    run(lost_and_late)
    print("UDP paced loopback", run(paced))
    print("UDP spread loopback", run(lambda: paced("spread")))
    missing_summary()
    print("UDP media checked pacing, loss, reordering, stale runs, CRCs and a lost AP summary.")
