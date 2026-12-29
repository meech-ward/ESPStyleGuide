# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Serve the embedded monitor UI against the C++ service and an ephemeral HTTPS archive."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

from aiohttp import web, WSMsgType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Archive import client, identity, serve

LOCAL = "127.0.0.1"


def millis():
    return time.monotonic_ns() // 1_000_000


class Device:
    def __init__(self, child, upload):
        self.child, self.upload = child, upload
        self.lock = asyncio.Lock()
        self.jobs = asyncio.Queue(4)
        self.reset_counters()
        self.page = (ROOT / "main/index.html").read_text().replace(
            '<html lang="en">', '<html lang="en" data-simulated>', 1)
        if '<html lang="en" data-simulated>' not in self.page:
            raise RuntimeError("Missing simulated data label")

    def reset_counters(self):
        self.start = millis()
        self.queued = self.sent = self.dropped = self.failed = self.retries = 0

    async def exchange(self, command):
        # Only the fixture drives SAMPLE, FAULT, LOSE and REBOOT. The HTTP
        # adapter below exposes the same read/edit commands as the firmware.
        async with self.lock:
            if command == "REBOOT":
                await self.jobs.join()
                self.reset_counters()
            now = millis() - self.start
            row = f"{now} {self.queued} {self.sent} {self.dropped} {self.failed} {self.retries} {command}\n"
            self.child.stdin.write(row.encode())
            await self.child.stdin.drain()
            reply = await asyncio.wait_for(self.child.stdout.readline(), 5)
            if not reply:
                raise RuntimeError("C++ service exited")
            if command.startswith("SAMPLE "):
                state = json.loads(reply)
                job = (int(state["boot"], 16), state["sequence"], now, state["ppm"],
                       state["temp_mc"], state["rh_milli"])
                try:
                    self.jobs.put_nowait(job)
                    self.queued += 1
                except asyncio.QueueFull:
                    self.dropped += 1
            return reply.decode().removesuffix("\n")

    async def record(self):
        while True:
            job = await self.jobs.get()
            try:
                confirmed = False
                for attempt in range(2):
                    try:
                        await asyncio.to_thread(self.upload, *job)
                    except ValueError:
                        break
                    except OSError:
                        if not attempt:
                            await asyncio.sleep(.25)
                            self.retries += 1
                            continue
                        break
                    else:
                        confirmed = True
                        break
                if confirmed:
                    self.sent += 1
                else:
                    self.failed += 1
            finally:
                self.queued -= 1
                self.jobs.task_done()

    async def dashboard(self, request):
        return web.Response(text=self.page, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def snapshot(self, request):
        panel = request.path == "/latest"
        return web.Response(text=await self.exchange("DISPLAY" if panel else "GET"),
                            content_type="text/plain" if panel else "application/json",
                            headers={"Cache-Control": "no-store"})

    async def websocket(self, request):
        ws = web.WebSocketResponse(max_msg_size=126)
        await ws.prepare(request)
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                break
            command = message.data
            if (command != "GET" and not command.startswith("SET ")) or "\n" in command or "\r" in command:
                command = "INVALID"
            await ws.send_str(await self.exchange(command))
        return ws


@asynccontextmanager
async def running(*, port=0, lose_first_ack=False, wrap_upload=None):
    with TemporaryDirectory(prefix="room-monitor-") as temp:
        directory = Path(temp)
        binary = directory / "device"
        subprocess.run([os.getenv("CXX", "c++"), "-std=c++26", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fno-rtti", "-fno-exceptions", "-pthread", "-I", ROOT / "main",
                        ROOT / "Host/device.cpp", "-o", binary], check=True)
        keys, db = directory / "identity", directory / "readings.sqlite"
        identity.make(keys)
        with serve.Server((LOCAL, 0), keys, db, lose_first_ack=lose_first_ack) as server:
            def upload(*reading):
                client.put(LOCAL, server.server_port, keys / "ca.pem", *reading)

            child = await asyncio.create_subprocess_exec(binary, stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.PIPE)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            device = Device(child, wrap_upload(upload) if wrap_upload else upload)
            worker = asyncio.create_task(device.record())
            app = web.Application()
            app.add_routes([web.get("/", device.dashboard), web.get("/latest", device.snapshot),
                            web.get("/api", device.snapshot), web.get("/ws", device.websocket)])
            runner = web.AppRunner(app, shutdown_timeout=1)
            try:
                await runner.setup()
                await web.TCPSite(runner, LOCAL, port).start()
                yield device, f"http://{LOCAL}:{runner.addresses[0][1]}", db
            finally:
                await runner.cleanup()
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker
                child.stdin.close()
                await child.wait()
                await asyncio.to_thread(server.shutdown)
                thread.join()


async def demo(port):
    async with running(port=port) as (device, address, _):
        print(f"Simulated room monitor at {address} (Ctrl-C to stop). All state is temporary.", flush=True)
        index = 0
        while True:
            ppm = round(885 + 178 * math.sin(index / 5) + 24 * math.cos(index / 2))
            temp = round(22250 + 740 * math.sin(index / 7))
            rh = round(48100 + 910 * math.cos(index / 6))
            await device.exchange(f"SAMPLE {ppm} {temp} {rh}")
            index += 1
            await asyncio.sleep(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    with suppress(KeyboardInterrupt):
        asyncio.run(demo(parser.parse_args().port))
