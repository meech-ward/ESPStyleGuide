# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5", "playwright==1.66.1"]
# ///
"""Join the C++ service, embedded UI, panel protocol and HTTPS history on loopback."""
import asyncio
from contextlib import closing
import json
import sqlite3
import threading

from aiohttp import ClientSession, ClientTimeout
from playwright.async_api import async_playwright, expect

from demo import running


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


async def exercise(session, browser):
    paused = threading.Event()
    resume = threading.Event()

    def hold_first(upload):
        def delayed(*job):
            paused.set()
            if not resume.wait(30):
                raise RuntimeError("Recorder was never released")
            upload(*job)
        return delayed

    async with running(lose_first_ack=True, wrap_upload=hold_first) as (device, url, database):
        async def live():
            async with session.get(url + "/api") as response:
                return await response.json()

        async def panel():
            async with session.get(url + "/latest") as response:
                return await response.text()

        async def sample(ppm):
            return json.loads(await device.exchange(f"SAMPLE {ppm} 22345 47890"))

        page = await browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            await page.goto(url)
            await expect(page.locator("#mode")).to_be_visible()
            await expect(page.locator("#connection")).to_have_text("Connected")
            await expect(page.locator("#warning")).to_have_text("Waiting")
            check(await panel() == "EMPTY error=0", "unexpected startup")
            first = await sample(846)
            boot = first["boot"]
            check(await asyncio.to_thread(paused.wait, 3), "archive never started")
            await expect(page.locator("#ppm")).to_have_text("846")
            await page.fill("#limit", "850")
            await page.click("#save")
            await expect(page.locator("#result")).to_have_text("Saved")
            await expect(page.locator("#warning")).to_have_text("Awaiting sample")
            check((await live())["revision"] == 2, "browser edit didn't reach the service")
            await sample(850)
            await expect(page.locator("#warning")).to_have_text("One high reading")
            check((await live())["streak"] == 1, "poll counted as sample")
            await sample(850)
            await expect(page.locator("#warning")).to_have_text("Warning active")
            for value in (852, 853, 854):
                await sample(value)
            s = await live()
            check((s["sequence"], s["queued"], s["dropped"], s["sent"]) == (6, 5, 1, 0),
                  f"unexpected backpressure {s}")
            check((await panel()).startswith(f"SAMPLE boot={boot} seq=6 ppm=854 "), "latest blocked by history")
            await device.exchange("FAULT")
            await expect(page.locator("#warning")).to_have_text("Sensor fault")
            check((await panel()).endswith(" error=264"), "panel missed sampler failure")
        finally:
            resume.set()

        await asyncio.wait_for(device.jobs.join(), 12)
        s = await live()
        check((s["sent"], s["retries"], s["failed"], s["queued"]) == (5, 1, 0, 0), "receipt accounting")
        await sample(855)
        await expect(page.locator("#warning")).to_have_text("One high reading")
        check("seq=7 ppm=855" in await panel() and (await panel()).endswith(" error=0"), "panel recovery")
        print("PASS  Browser limit, two different conversions, blocked receiver, overflow, fault and recovery")

        async with session.ws_connect(url + "/ws") as a, session.ws_connect(url + "/ws") as b:
            async def edit(socket, version, limit):
                await socket.send_str(f"SET {version['boot']} {version['revision']} {limit}")
                return await socket.receive_json(timeout=5)

            await page.fill("#limit", "950")
            results = await asyncio.gather(edit(a, s, 900), edit(b, s, 1100))
            check(sorted(result["result"] for result in results) == ["conflict", "saved"], "two writers won")
            await expect(page.locator("#save")).to_be_disabled()
            await expect(page.locator("#result")).to_contain_text("Settings changed")
            await page.click("#reset")
            before = await live()
            check(before["limit"] in (900, 1100) and before["revision"] == 3, "bad winner")
            await device.exchange("LOSE")
            lost = await edit(a, before, 1200)
            check(lost["result"] == "uncertain" and lost["uncertain"] and lost["revision"] == 4 and
                  lost["limit"] == before["limit"], "lost confirmation misrepresented")
            await expect(page.locator("#notice")).to_contain_text("uncertain")
            await device.exchange("REBOOT")
            new = await live()
            check(new["boot"] != boot and new["revision"] == 1 and new["limit"] == 1200 and
                  not new["uncertain"] and not new["sequence"], "simulated restart")
            check((await edit(b, first, 500))["result"] == "conflict", "old boot accepted")
            check(await panel() == "EMPTY error=0", "old boot retained")
            await expect(page.locator("#limit")).to_have_value("1200")
            await expect(page.locator("#ppm")).to_have_text("—")
            await sample(860)
            await expect(page.locator("#ppm")).to_have_text("860")
        check(not errors, str(errors))
        print("PASS  Concurrent WebSockets, stale draft, uncertain save, reboot, old edit rejected")

        await asyncio.wait_for(device.jobs.join(), 8)
        with closing(sqlite3.connect(database)) as connection:
            rows = connection.execute("SELECT boot, sequence, ppm, temp_mc, rh_milli, time_ms "
                                      "FROM readings ORDER BY boot, sequence").fetchall()
        expected = [(boot, i, ppm) for i, ppm in enumerate([846, 850, 850, 852, 853], 1)]
        expected += [(boot, 7, 855), (new["boot"], 1, 860)]
        check([r[:3] for r in rows] == expected and all(r[3:5] == (22345, 47890) for r in rows),
              f"history disagrees with device {rows}")
        check(rows[0][-1] == first["uptime_ms"] and rows[-1][-1] <= (await live())["uptime_ms"],
              "wrong acquisition timestamp")
        print("PASS  SQLite has exactly seven expected rows across two boots after lost ACK and one drop")


async def main():
    async with async_playwright() as playwright, ClientSession(timeout=ClientTimeout(total=8)) as session:
        browser = await playwright.chromium.launch()
        try:
            async with asyncio.timeout(80):
                await exercise(session, browser)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
