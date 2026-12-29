# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5", "playwright==1.66.1"]
# ///
"""Exercise restart.py against the local C++ service, including the reset barrier."""
import asyncio
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "Host"))
from demo import running


async def main():
    async with running() as (device, url, _):
        await device.exchange("SAMPLE 520 23000 50500")
        process = await asyncio.create_subprocess_exec(
            sys.executable, HERE / "restart.py", "127.0.0.1", "--port", url.rsplit(":", 1)[1],
            "--write", stdout=asyncio.subprocess.PIPE)
        try:
            ready = False
            async with asyncio.timeout(45):
                async for line in process.stdout:
                    print(line.decode().rstrip())
                    if line.startswith(b"READY "):
                        if ready:
                            raise ValueError("duplicate restart request")
                        ready = True
                        await device.exchange("REBOOT")
                        await device.exchange("SAMPLE 515 22900 50500")
                if await process.wait() or not ready:
                    raise ValueError("browser trial did not complete")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


if __name__ == "__main__":
    asyncio.run(main())
