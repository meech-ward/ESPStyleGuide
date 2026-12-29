# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Compare one Room Monitor WebSocket edit with an independently operated BLE console."""
import argparse
import asyncio
from ipaddress import IPv4Address
import re
import select
import sys
from time import monotonic_ns

from aiohttp import ClientSession, ClientTimeout, ClientWSTimeout


def require(ok, message):
    if not ok:
        raise ValueError(message)


def valid(value):
    return type(value) is int and (value == 0 or 400 <= value <= 5000)


def winner():
    # One interactive command on the Mac or Linux test host.
    require(select.select([sys.stdin], [], [], 120)[0], "timed out waiting for BLE save")
    return int(sys.stdin.readline())


def check_pair(before, after):
    require(before["boot"] == after["boot"] and before["uptime_ms"] <= after["uptime_ms"],
            "monitor restarted during the edit")


async def request(ws, line="GET"):
    async with asyncio.timeout(6):
        await ws.send_str(line)
        reply = await ws.receive_json()
    require(valid(reply["limit"]) and not reply["uncertain"] and not reply["storage_error"],
            "unknown or uncertain setting")
    if line == "GET":
        require(reply["result"] == "none", "unexpected reply to GET")
    return reply


async def compete(address, value, *, write=False, fresh=False):
    require(write and valid(value), "use --write and a valid threshold")
    timeout = ClientWSTimeout(ws_receive=6, ws_close=2)
    async with ClientSession(timeout=ClientTimeout(total=6)) as session, \
            session.ws_connect(f"http://{address}/ws", timeout=timeout) as ws:
        draft = await request(ws)
        boot, rev, start = draft["boot"], draft["revision"], draft["limit"]
        require(re.fullmatch(r"[0-9a-f]{16}", boot) and int(boot, 16), "invalid boot ID")
        require(start != value and type(rev) is int and 1 <= rev < 4294967295,
                "choose a different limit or check the revision")
        print(f"READY boot={boot} rev={rev} limit={start} mode={'fresh' if fresh else 'stale'}", flush=True)
        if fresh:
            before, applied, expected = draft, value, "saved"
        else:
            applied = winner()
            require(valid(applied) and applied not in (start, value), "choose three distinct limits")
            before = await request(ws)
            check_pair(draft, before)
            require(before["revision"] == rev + 1 and before["limit"] == applied and before["latest"] == "saved",
                    "expected one confirmed intervening edit")
            print(f"OBSERVED rev={rev+1} limit={applied}", flush=True)
            expected = "conflict"

        line = f"SET {boot} {rev} {value}"
        print(f"SEND {line}", flush=True)
        began = monotonic_ns()
        reply = await request(ws, line)
        elapsed = (monotonic_ns() - began) // 1000
        print(f"REPLY result={reply['result']} rev={reply['revision']} limit={reply['limit']} "
              f"round_trip_us={elapsed}", flush=True)
        check_pair(before, reply)
        require(reply["result"] == expected, f"expected {expected}")
        confirmed = await request(ws)
        check_pair(reply, confirmed)
        for state in (reply, confirmed):
            require((state["revision"], state["limit"], state["latest"]) == (rev + 1, applied, expected),
                    "unexpected settings after SET")
        print(f"PASS boot={boot} rev={rev+1} limit={applied} latest={expected}", flush=True)
        return confirmed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=IPv4Address)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--write", action="store_true", required=True, help="allow one SET on the test monitor")
    parser.add_argument("--set", type=int, required=True, dest="value", help="proposed WebSocket threshold")
    parser.add_argument("--fresh", action="store_true", help="save immediately instead of waiting for a BLE edit")
    args = parser.parse_args()
    try:
        asyncio.run(compete(f"{args.monitor}:{args.port}", args.value, write=args.write, fresh=args.fresh))
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(f"STOP  {type(exc).__name__} {exc}. Read back before any further edit.")
