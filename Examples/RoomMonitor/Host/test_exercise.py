# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Run the hardware client against two real preview sockets and the firmware service."""
import asyncio
import json
from unittest.mock import patch

from demo import running
from exercise import ask, compare, exercise
from observe import require


async def run():
    async with running() as (device, url, _):
        address = url.removeprefix("http://")
        exchange = device.exchange

        async def state(command="GET"):
            return json.loads(await exchange(command))

        async def sample(ppm):
            return await state(f"SAMPLE {ppm} 22500 45000")

        async def save(value):
            before = await state()
            return await state(f"SET {before['boot']} {before['revision']} {value}")

        try:
            await exercise(address)
        except ValueError as error:
            require("--write" in str(error), "unexpected opt-in failure")
        else:
            raise AssertionError("write exercise did not require explicit opt-in")

        await sample(900)
        for initial, readings, warnings in [
            (1000, [900, 900], ["pending", "active"]),
            (400, [400, 399], ["pending", "normal"]),
            (0, [399, 399], ["normal", "normal"]),
        ]:
            if (await state())["limit"] != initial:
                await save(initial)
            first = await state()
            observed = []
            writes = []
            # Supply one fresh conversion between /api and /latest on each
            # poll after enabling 400. Both WebSockets must see the same data.
            async def advancing(command):
                if command.startswith("SET "):
                    writes.append(command)
                if command == "DISPLAY" and len(writes) == 3 and len(observed) < 2:
                    current = await sample(readings[len(observed)])
                    observed.append(current["warning"])
                return await exchange(command)

            with patch.object(device, "exchange", advancing):
                after = await exercise(address, write=True)
            require(observed == warnings and (await state())["limit"] == initial, "warning or restoration")
            values = [0, 5000, 400] + ([] if initial == 400 else [initial])
            require([int(w.split()[-1]) for w in writes] == values, "unexpected edit")
            require(after["revision"] == first["revision"] + len(writes) - 1, "unexpected revision")

        current = await state()
        try:
            compare(current, current | {"warning": "active"})
        except ValueError as error:
            require("duplicate" in str(error), "unexpected duplicate failure")
        else:
            raise AssertionError("a poll changed the warning")

        # The service really commits the edit. Hide its reply from the caller.
        before = await save(850)
        calls = []

        async def lose_reply(ws, command="GET"):
            result = await ask(ws, command)
            if command.startswith("SET "):
                calls.append(command)
                raise TimeoutError("scripted reply loss")
            return result

        with patch("exercise.ask", lose_reply):
            try:
                await exercise(address, write=True)
            except TimeoutError as error:
                require(str(error) == "scripted reply loss", "unexpected timeout")
            else:
                raise AssertionError("unconfirmed edit did not stop the run")
        after = await state()
        require(len(calls) == 1 and after["limit"] == 0 and after["revision"] == before["revision"] + 1,
                "lost reply led to a retry or automatic rollback")
    print("PASS  Explicit opt-in, three starting limits, conversions during polls and lost confirmation")


if __name__ == "__main__":
    asyncio.run(run())
