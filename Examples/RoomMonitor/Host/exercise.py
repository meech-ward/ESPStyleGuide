# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Exercise two writers on a dedicated Room Monitor with a fresh sensor reading."""
import argparse
import asyncio
from ipaddress import IPv4Address
from time import monotonic_ns

from aiohttp import ClientSession, ClientTimeout, ClientWSTimeout, TCPConnector

from observe import check, check_pair, require


async def ask(socket, command="GET"):
    async with asyncio.timeout(6):
        await socket.send_str(command)
        return await socket.receive_json()


def healthy(state):
    require(state["sequence"] > 0 and not state["sensor_error"] and 0 <= state["age_ms"] < 12000,
            "need a fresh conversion and a working sensor")
    require(not state["uncertain"] and not state["storage_error"], "check storage before editing")


def compare(previous, current):
    check_pair(previous, current)
    healthy(current)
    require((current["revision"], current["limit"]) == (previous["revision"], previous["limit"]),
            "setting changed outside this exercise")
    if current["sequence"] == previous["sequence"]:
        require((current["streak"], current["warning"]) == (previous["streak"], previous["warning"]),
                "duplicate observation changed the warning")
        return
    if current["limit"] == 0:
        require(current["warning"] == "disabled" and not current["streak"], "warning remained enabled")
        return
    require(current["sequence"] == previous["sequence"] + 1, "missed a conversion between reads")
    gap = current["uptime_ms"] - current["age_ms"] - (previous["uptime_ms"] - previous["age_ms"])
    require(gap > 0, "acquisition time did not advance")
    streak = previous["streak"] if gap < 12000 else 0
    expected = min(2, streak + 1) if current["ppm"] >= current["limit"] else 0
    require(current["streak"] == expected and current["warning"] == ("normal", "pending", "active")[expected],
            "warning does not follow consecutive conversions")


async def edit(socket, draft, value, *, stale_against=None):
    command = f"SET {draft['boot']} {draft['revision']} {value}"
    print(f"send {command}", flush=True)
    start = monotonic_ns()
    # One send. A missing reply stops the trial, including the restoration step.
    reply = await ask(socket, command)
    elapsed = (monotonic_ns() - start) // 1000
    print(f"result={reply['result']} rev={reply['revision']} limit={reply['limit']} "
          f"seq={reply['sequence']} warning={reply['warning']} round_trip_us={elapsed}", flush=True)
    if stale_against is not None:
        require(reply["result"] == "conflict", "stale edit did not conflict")
        compare(stale_against, reply)
        return reply

    check_pair(draft, reply)
    healthy(reply)
    require(reply["result"] == "saved" and reply["revision"] == draft["revision"] + 1
            and reply["limit"] == value, "save failed or another writer intervened")
    if value == 0:
        require(reply["warning"] == "disabled" and not reply["streak"], "zero did not disable warnings")
    elif reply["sequence"] == draft["sequence"] or reply["warning"] == "awaiting":
        require(reply["warning"] == "awaiting" and not reply["streak"], "counted an old sample after edit")
    else:
        # A conversion can arrive between applying the edit and copying the reply.
        high = reply["ppm"] >= value
        require(reply["streak"] == int(high) and reply["warning"] == ("pending" if high else "normal"),
                "unexpected first conversion after save")
    return reply


async def trial(session, left, right):
    async def views(previous=None):
        async with session.get("/api", allow_redirects=False) as response:
            response.raise_for_status()
            before = await response.json()
        async with session.get("/latest", allow_redirects=False) as response:
            response.raise_for_status()
            panel = await response.text()
        first = await ask(left)
        second = await ask(right)
        seq = check(before, panel, first, previous)
        require(second["result"] == "none", "second reader received an edit result")
        if previous is not None:
            compare(previous, before)
        compare(before, first)
        compare(first, second)
        print(f"api={before['sequence']} panel={seq} left={first['sequence']} right={second['sequence']} "
              f"rev={second['revision']} ppm={second['ppm']} warning={second['warning']} "
              f"streak={second['streak']} min_heap={before['min_heap']} http_stack={before['stack']}",
              flush=True)
        return first, second

    a, b = await views()
    original = a["limit"]
    require(type(original) is int and (original == 0 or 400 <= original <= 5000), "unknown starting limit")
    print(f"boot={a['boot']} initial_limit={original} revision={a['revision']}", flush=True)
    off = await edit(left, a, 0)
    conflict = await edit(right, b, 5000, stale_against=off)
    _, fresh = await views(conflict)
    state = await edit(right, fresh, 400)
    start = state["sequence"]
    async with asyncio.timeout(23):
        while state["sequence"] < start + 2:
            await asyncio.sleep(1)
            _, state = await views(state)

    # Only restore a known value against the last confirmed revision.
    a, _ = await views(state)
    if original != 400:
        state = await edit(left, a, original)
    _, final = await views(state)
    require(final["limit"] == original, "original threshold was not restored")
    return final


async def exercise(address, *, write=False):
    require(write, "write access requires --write")
    timeout = ClientWSTimeout(ws_receive=6, ws_close=2)
    async with asyncio.timeout(45), ClientSession(base_url=f"http://{address}",
                                                  connector=TCPConnector(limit=3),
                                                  timeout=ClientTimeout(total=6)) as session:
        async with session.ws_connect("/ws", timeout=timeout) as a, session.ws_connect("/ws", timeout=timeout) as b:
            final = await trial(session, a, b)
    print(f"PASS  Two writers, conflict, panel, warning progression and restored limit={final['limit']} "
          f"rev={final['revision']}", flush=True)
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=IPv4Address)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--write", action="store_true", required=True, help="persist test edits on this monitor")
    options = parser.parse_args()
    try:
        asyncio.run(exercise(f"{options.monitor}:{options.port}", write=options.write))
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(f"STOP  {type(exc).__name__} {exc}. Check the current limit before another edit.")
