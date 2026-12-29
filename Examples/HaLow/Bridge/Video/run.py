"""Compare command age beside synthetic frames on shared and independent TCP streams."""
import argparse
import asyncio
import json
from pathlib import Path
import secrets
import select
import struct
import subprocess
import sys
import tempfile
import time

from replay import PERIOD, PHASE, require, summarize

# Trial nonce, lane (frame=0 or command=1), sequence. A reply appends peer read time.
HEADER = struct.Struct("!QBH")
STAMP = struct.Struct("!Q")
PORT = 42330


def now():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000


def body(kib, seq):
    return bytes([seq % 251]) * (kib * 1024)


async def serve(host, nonce, kib, split):
    async def consume(reader, writer):
        lane = writer.get_extra_info("sockname")[1] - PORT
        try:
            while True:
                header = await reader.readexactly(HEADER.size)
                trial, kind, seq = HEADER.unpack(header)
                require(trial == nonce and kind in (0, 1) and (not split or lane == kind), "Wrong stream")
                if not kind:
                    expected = body(kib, seq)
                    require(kib and await reader.readexactly(len(expected)) == expected, "Bad frame")
                writer.write(header + STAMP.pack(now()))
                await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()

    servers = [await asyncio.start_server(consume, host, PORT + i) for i in range(1 + split)]
    print("READY", flush=True)
    await asyncio.gather(*(server.serve_forever() for server in servers))


async def offer(host, nonce, kib, split, seconds, credits):
    streams = [await asyncio.open_connection(host, PORT + i) for i in range(1 + split)]
    queues = [asyncio.Queue() for _ in streams]
    pending = 0
    rows = [[], []]
    start = now() + 50_000

    async def collect(reader, queue):
        nonlocal pending
        while True:
            request = await queue.get()
            if request is None:
                return
            header, kind, row = request
            reply = await reader.readexactly(HEADER.size + STAMP.size)
            ack = now() - start
            require(reply[:HEADER.size] == header, "Unexpected acknowledgment")
            row.extend([STAMP.unpack_from(reply, HEADER.size)[0] - start, ack])
            if not kind:
                pending -= 1
            elif row[0] == 0:
                print("First command acknowledged", file=sys.stderr, flush=True)

    readers = [asyncio.create_task(collect(pair[0], q)) for pair, q in zip(streams, queues)]
    try:
        for seq in range(20 * seconds):
            for kind in range(2):
                if not kind and not kib:
                    continue
                due = seq * PERIOD + kind * PHASE
                while now() < start + due:
                    await asyncio.sleep((start + due - now()) / 1_000_000)
                tick = now() - start
                row = [seq, tick]
                rows[kind].append(row)
                if not kind:
                    if pending >= credits or tick >= due + PERIOD:
                        continue
                    pending += 1
                lane = kind if split else 0
                header = HEADER.pack(nonce, kind, seq)
                queues[lane].put_nowait((header, kind, row))
                # Outstanding frame count already bounds the user-space write queue.
                # Awaiting a slow stream here would also block the independent command task.
                streams[lane][1].write(header if kind else header + body(kib, seq))
        for q in queues:
            q.put_nowait(None)
        await asyncio.gather(*readers)
    finally:
        for job in readers:
            job.cancel()
        for _, writer in streams:
            writer.close()
    return dict(format=1, origin_us=start, seconds=seconds, credits=credits, kib=kib,
                network="loopback" if host == "127.0.0.1" else "ethernet",
                path="split" if split else "shared", frames=rows[0], commands=rows[1])


def video(args):
    host = "127.0.0.1" if args.loopback else "192.0.2.1"
    nonce = secrets.randbits(64)

    def worker(pid, role):
        enter = ["nsenter", "-t", str(pid), "--net"] if pid else []
        return enter + [sys.executable, "-B", str(Path(__file__).resolve()), role, host,
                        str(nonce), str(args.kib), str(int(args.path == "split"))]

    with subprocess.Popen(worker(args.listener, "--serve"), stdout=subprocess.PIPE) as server:
        try:
            require(select.select([server.stdout], [], [], 6)[0] and server.stdout.readline() == b"READY\n",
                    "Listener did not start")
            cmd = worker(args.sender, "--offer") + [str(args.seconds), str(args.credits)]
            trace = json.loads(subprocess.check_output(cmd, timeout=args.seconds + 10))
        finally:
            server.terminate()
    return trace


def measure(args):
    if args.audio:
        # Read job output only after it has finished. A pipe could fill during the video run.
        script = Path(__file__).resolve().parents[1] / "Audio" / "run.py"
        endpoints = ["--loopback"] if args.loopback else [str(args.listener), str(args.sender)]
        cmd = [sys.executable, "-B", str(script), *endpoints, "--with-origin",
               "--seconds", str(args.seconds + 3)]
        with tempfile.TemporaryFile() as output, subprocess.Popen(cmd, stdout=output) as job:
            try:
                time.sleep(6 if args.loopback else 3)
                trace = video(args)
                require(job.wait(timeout=10) == 0, "Audio process failed")
                output.seek(0)
                trace["audio"] = audio = json.load(output)
                trace["offset_us"] = trace["origin_us"] - audio.pop("origin_us")
            finally:
                if job.poll() is None:
                    job.kill()
    else:
        trace = video(args)
    del trace["origin_us"]
    trace["stats"] = summarize(trace)
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listener", type=int, nargs="?")
    parser.add_argument("sender", type=int, nargs="?")
    parser.add_argument("--loopback", action="store_true")
    parser.add_argument("--audio", action="store_true", help="overlap UDP audio with the video interval")
    parser.add_argument("--kib", type=int, choices=(0, 12, 24, 40), required=True)
    parser.add_argument("--path", choices=("shared", "split"), required=True)
    parser.add_argument("--credits", type=int, choices=(1, 8), required=True)
    parser.add_argument("--seconds", type=int, default=8)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30:
        parser.error("Choose 1..30 seconds")
    if args.loopback:
        if args.listener is not None or args.sender is not None:
            parser.error("Omit PIDs for loopback")
    else:
        if not all(pid and pid > 0 for pid in (args.listener, args.sender)):
            parser.error("Specify two namespace PIDs or --loopback")
        nets = [Path(f"/proc/{pid}/ns/net") for pid in (args.listener, args.sender, "self")]
        require(len({n.stat().st_ino for n in nets}) == 3, "Need separate endpoint namespaces")
    print(json.dumps(measure(args), separators=(",", ":")))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        asyncio.run(serve(sys.argv[2], *map(int, sys.argv[3:])))
    elif sys.argv[1:2] == ["--offer"]:
        task = offer(sys.argv[2], *map(int, sys.argv[3:]))
        print(json.dumps(asyncio.run(asyncio.wait_for(task, int(sys.argv[6]) + 6))))
    else:
        main()
