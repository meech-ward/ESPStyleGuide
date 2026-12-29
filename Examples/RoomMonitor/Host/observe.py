# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Read-only steady-state check for one monitor. Run against the preview or the bench."""
import argparse
import asyncio
from ipaddress import IPv4Address
import re

ROW = re.compile(r"SAMPLE boot=([0-9a-f]{16}) seq=(\d+) ppm=(\d+) temp_mc=(-?\d+) "
                 r"rh_milli=(\d+) age_ms=(\d+) error=(-?\d+)")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def measurements(state):
    return state["ppm"], state["temp_mc"], state["rh_milli"]


def check_pair(earlier, later):
    require(earlier["boot"] == later["boot"] and earlier["sequence"] <= later["sequence"],
            "producer restarted or sequence regressed")
    require(earlier["revision"] <= later["revision"] and earlier["uptime_ms"] <= later["uptime_ms"],
            "revision or uptime regressed")
    if earlier["sequence"] == later["sequence"]:
        require(measurements(earlier) == measurements(later), "one identity has different measurements")
        require(earlier["uptime_ms"] - earlier["age_ms"] == later["uptime_ms"] - later["age_ms"],
                "one identity has different acquisition times")


def check(before, panel, after, previous=None):
    # Bracket the panel request. One new conversion can legitimately arrive
    # between any two requests, even while the monitor is perfectly healthy.
    match = ROW.fullmatch(panel)
    require(match, "missing or malformed panel reading")
    boot, *fields = match.groups()
    seq, ppm, temp, rh, age, error = map(int, fields)
    require(before["boot"] == boot == after["boot"], "monitor restarted during observation")
    require(0 < before["sequence"] <= seq <= after["sequence"], "panel outside snapshot interval")
    require(not error and age < 12000, "panel has a sensor fault or stale sample")
    compared = False
    for state, first in ((before, True), (after, False)):
        require(state["result"] == "none" and not state["sensor_error"]
                and 0 <= state["age_ms"] < 12000 and state["age_ms"] <= state["uptime_ms"],
                "unexpected edit result, sensor fault or stale response")
        if state["sequence"] == seq:
            compared = True
            require(measurements(state) == (ppm, temp, rh),
                    "one identity has different measurements")
            require(state["age_ms"] <= age if first else state["age_ms"] >= age, "age went backwards")
    require(compared, "no matching observation on either side of the panel request")
    if previous is not None:
        check_pair(previous, before)
    check_pair(before, after)
    return seq


async def observe(address, polls):
    from aiohttp import ClientSession, ClientTimeout

    url = f"http://{address}"
    seen = set()
    previous = None
    async with ClientSession(timeout=ClientTimeout(total=6)) as session, session.ws_connect(url + "/ws") as ws:
        for i in range(polls):
            if i:
                await asyncio.sleep(1)
            async with session.get(url + "/api", allow_redirects=False) as reply:
                reply.raise_for_status()
                before = await reply.json()
            async with session.get(url + "/latest", allow_redirects=False) as reply:
                reply.raise_for_status()
                panel = await reply.text()
            await ws.send_str("GET")
            after = await ws.receive_json(timeout=6)
            seq = check(before, panel, after, previous)
            previous = after
            seen.add(seq)
            print(f"poll={i+1} boot={before['boot']} panel={seq} ws={after['sequence']} "
                  f"rev={after['revision']} warning={after['warning']} sent={after['sent']} "
                  f"dropped={after['dropped']} failed={after['failed']} min_heap={after['min_heap']}", flush=True)
    require(len(seen) >= 2, "no new conversion. Start after the first reading and allow two sample periods")
    print(f"PASS  {polls} matching HTTP, panel and WebSocket checks over {len(seen)} panel identities")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=IPv4Address)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--polls", type=int, default=15)
    options = parser.parse_args()
    asyncio.run(observe(f"{options.monitor}:{options.port}", options.polls))
