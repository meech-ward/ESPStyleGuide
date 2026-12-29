# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Drive the one-write CLI over a pipe against the local Room Monitor preview."""
import asyncio
import json
from pathlib import Path
import sys

from demo import running
from observe import require


async def run():
    async with running() as (device, url, _):
        args = [sys.executable, "-B", Path(__file__).with_name("compete.py"),
                "127.0.0.1", "--port", url.rsplit(":", 1)[1], "--set", "700"]

        async def exchange(line="GET"):
            return json.loads(await device.exchange(line))

        async def set_as_console(draft, value):
            return await exchange(f"SET {draft['boot']} {draft['revision']} {value}")

        async def trial(*options, intervening=None, supplied=800, expect=None):
            process = await asyncio.create_subprocess_exec(*args, *options, stdin=asyncio.subprocess.PIPE,
                                                            stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.PIPE)
            try:
                ready = await process.stdout.readline()
                if intervening is not None:
                    require(ready.startswith(b"READY "), "CLI exited before second writer")
                    for value in intervening:
                        if value == "reset":
                            await exchange("REBOOT")
                        else:
                            result = await set_as_console(await exchange(), value)
                            require(result["result"] == "saved", "console edit failed")
                output, errors = await process.communicate(f"{supplied}\n".encode() if intervening is not None else b"")
                print((ready + output).decode(), end="")
                if expect:
                    require(not process.returncode and output.count(b"SEND ") == 1 and
                            f"latest={expect}".encode() in output, errors.decode() or "wrong result")
                else:
                    require(process.returncode and b"SEND " not in output, "unexpected write")
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()

        await exchange("SAMPLE 925 21000 46000")
        await trial()
        await trial("--write", intervening=[])
        await trial("--write", intervening=[900])
        await trial("--write", intervening=[850, 800])
        await trial("--write", intervening=["reset", 950], supplied=950)
        await trial("--write", intervening=[800], expect="conflict")
        old = await exchange()
        require(old["limit"] == 800, "stale client changed the setting")
        await trial("--write", "--fresh", expect="saved")
        losing = await set_as_console(old, 500)
        require(losing["result"] == "conflict" and losing["limit"] == 700, "stale console changed the setting")
    print("PASS  Both writer orders and five refusals before sending")


if __name__ == "__main__":
    asyncio.run(run())
