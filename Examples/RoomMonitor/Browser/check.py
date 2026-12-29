# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5", "playwright==1.66.1"]
# ///
"""Exercise the embedded page in a fresh Chromium context over loopback."""
import argparse
import asyncio
from pathlib import Path

from aiohttp import web
from playwright.async_api import async_playwright, expect

PAGE = Path(__file__).resolve().parents[1] / "main/index.html"
BOOT = "00001234abcd5678"


def reading(n, ppm, **overrides):
    state = dict(boot=BOOT, revision=1, limit=1000, from_default=True,
                 uncertain=False, latest="none", result="none", ppm=ppm,
                 temp_mc=23420, rh_milli=48310, sequence=n, age_ms=320,
                 sensor_error=0, storage_error=0, warning="normal", streak=0,
                 uptime_ms=3900320+n*5000, queued=0, sent=n, dropped=0, failed=0,
                 retries=0, heap=117312, min_heap=110000, stack=3024)
    return state | overrides


def check(ok, description):
    if not ok:
        raise RuntimeError(description)


class Monitor:
    """Deliberately withhold, lose and delay replies. Never open a real interface."""
    def __init__(self):
        self.requests = asyncio.Queue()
        self.connections = 0
        self.commands = []
        self.current = None

    async def serve(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        async for msg in ws:
            self.commands.append(msg.data)
            self.requests.put_nowait((ws, msg.data))
        return ws

    async def receive(self, expected="GET", timeout=9):
        ws, cmd = await asyncio.wait_for(self.requests.get(), timeout)
        # A poll can start while Playwright is clicking Save. Release that
        # single GET with its pre-edit snapshot to flush the queued write.
        if expected.startswith("SET ") and cmd == "GET" and self.current:
            await ws.send_json(self.current)
            ws, cmd = await asyncio.wait_for(self.requests.get(), timeout)
        check(cmd == expected, f"Expected {expected} but got {cmd}")
        return ws

    async def reply(self, s, expected="GET"):
        ws = await self.receive(expected)
        await ws.send_json(s)
        self.current = s | {"result":"none"}
        return ws


async def exercise(page, url, monitor, output):
    errors = []
    page.on("pageerror", errors.append)

    async def shown(selector, text):
        await expect(page.locator("#"+selector)).to_have_text(text)

    async def contains(selector, text):
        await expect(page.locator("#"+selector)).to_contain_text(text)

    async def submit(value):
        await page.locator("#limit").fill(value)
        await page.locator("#save").click()

    async def capture(name, width, height):
        await page.set_viewport_size({"width": width, "height": height})
        await page.wait_for_function("() => document.documentElement.scrollWidth <= innerWidth")
        if output:
            await page.screenshot(path=output / ("room-" + name + ".png"), full_page=True)

    await page.goto(url + ("?sim" if output else ""))
    await expect(page.locator("#mode")).to_be_visible(visible=bool(output))
    await shown("connection", "Connecting")
    await expect(page.locator("#save")).to_be_disabled()
    await monitor.reply(reading(0, None, warning="unavailable", age_ms=None,
                                temp_mc=None, rh_milli=None))
    await shown("connection", "Connected")
    await shown("warning", "Waiting")
    await shown("ppm", "—")

    # The sensor has its own synthetic clock. Chromium still polls once per second.
    trace = [672, 680, 674, 696, 708, 724, 718, 722, 704, 712, 738, 755, 742, 752, 783,
             788, 803, 818, 812, 805, 822, 834, 829, 830, 822, 799, 775, 768, 775, 783,
             779, 759, 744, 752, 744, 750, 758, 779, 788, 774, 784, 792, 806, 818, 815,
             818, 828, 812, 805, 812, 821, 817, 833, 837, 842, 839, 850, 859, 852, 846]
    if not output:
        trace = trace[-4:]
    for n, value in enumerate(trace, start=1):
        await monitor.reply(reading(n, value))
    await shown("ppm", "846")
    await shown("temp", "23.4")
    await shown("rh", "48.3")
    await shown("warning", "Below limit")
    await expect(page.locator("#plot")).to_have_attribute("aria-label",
        f"{len(trace)} readings, {min(trace)} to {max(trace)} ppm in the last 300 seconds")
    await capture("desktop", 1360, 900)
    await capture("mobile", 390, 844)
    await page.get_by_role("button", name="1 min").click()
    await expect(page.locator("[data-window='60']")).to_have_attribute("aria-pressed", "true")
    await submit("399")
    await contains("result", "whole number")
    await page.locator("#disable").click()
    await expect(page.locator("#limit")).to_have_value("0")
    await page.locator("#reset").click()
    await expect(page.locator("#limit")).to_have_value("1000")

    # Saving while a GET is in flight is queued behind it. A competing BLE edit wins.
    ws = await monitor.receive()
    await submit("950")
    await asyncio.sleep(1.1)
    check(monitor.requests.empty(), "Two requests outstanding")
    state = reading(n, 846, limit=800, from_default=False, latest="saved", revision=2, warning="awaiting")
    await ws.send_json(state)
    await contains("result", "Settings changed")
    await shown("warning", "Awaiting sample")
    await expect(page.locator("#save")).to_be_disabled()
    await expect(page.locator("#limit")).to_have_value("950")
    await page.locator("#reset").click()
    await expect(page.locator("#limit")).to_have_value("800")

    state.update(sequence=n+1, uptime_ms=state["uptime_ms"]+5000, warning="pending", streak=1)
    await monitor.reply(state)
    await shown("warning", "One high reading")
    await monitor.reply(state)
    await shown("warning", "One high reading")
    state.update(sequence=n+2, uptime_ms=state["uptime_ms"]+5000, warning="active", streak=2)
    await monitor.reply(state)
    await shown("warning", "Warning active")
    await capture("active", 320, 680)

    # Lose the confirmation of a real edit. An uncertainty flag can outlive the reply.
    await submit("900")
    state.update(revision=3, latest="uncertain", uncertain=True, storage_error=-1)
    await monitor.reply(state | {"result":"uncertain"}, f"SET {BOOT} 2 900")
    await contains("notice", "Saved value uncertain")
    await contains("applied", "800")
    await monitor.reply(state | {"latest":"rejected"})
    await contains("notice", "Saved value uncertain")
    await page.locator("#reset").click()
    await page.locator("#disable").click()
    await page.locator("#save").click()
    state.update(limit=0, warning="disabled", streak=0, revision=4, latest="saved",
                 storage_error=0, uncertain=False)
    await monitor.reply(state | {"result":"saved"}, f"SET {BOOT} 3 0")
    await shown("warning", "Disabled")
    await shown("result", "Saved")
    await shown("notice", "")

    # Both an old value and a live failure are possible. Reject a broken reply.
    await monitor.reply(state | {"sensor_error":264, "warning":"unavailable"})
    await shown("warning", "Sensor fault")
    await shown("ppm", "846")
    state.update(sequence=n+3, uptime_ms=state["uptime_ms"] + 16680, age_ms=12000, warning="stale")
    await monitor.reply(state)
    await shown("warning", "Stale")
    await monitor.reply(state | {"ppm":-1})
    await shown("connection", "Reconnecting")
    await shown("warning", "Offline")
    await shown("ppm", "846")

    # Listener waits through a fresh handshake without a report.
    ws = await monitor.receive()
    await shown("connection", "Refreshing")
    await expect(page.locator("#save")).to_be_disabled()
    await page.wait_for_function("document.querySelector('#connection').textContent === 'Reconnecting'",
                                 timeout=12000)
    state = reading(1, 644, boot="123456780000abcd", revision=1, uptime_ms=5000)
    await monitor.reply(state)
    check(ws.closed, "Silent socket not retired")
    await shown("ppm", "644")
    await contains("result", "restarted")
    await expect(page.locator("#plot")).to_have_attribute("aria-label",
        "1 reading, 644 to 644 ppm in the last 60 seconds")

    # A lost reply does not authorize a replay, even when the operator's edit survived.
    await submit("750")
    ws = await monitor.receive("SET 123456780000abcd 1 750")
    await ws.close()
    await contains("result", "Save reply lost")
    await monitor.reply(state | {"revision":2, "limit":750, "from_default":False, "latest":"saved",
                                 "warning":"awaiting"})
    await shown("connection", "Connected")
    await contains("result", "Save reply lost")
    await contains("applied", "750")
    await expect(page.locator("#save")).to_be_disabled()
    await page.locator("#reset").click()
    await page.locator("summary").click()
    await contains("details", "123456780000abcd")
    await contains("details", "Unavailable" if output else "117312 B")
    await capture("diagnostics", 375, 812)
    check(sum(cmd.startswith("SET") for cmd in monitor.commands) == 3, "Unexpected SET count")
    check(not errors, repr(errors))
    print(f"{monitor.connections} connections, 3 edits. Validation, competing update, silent "
          "connection, uncertain save, fault, restart and lost reply passed.")


async def continuity(page, url, monitor, output):
    if not output:
        await page.clock.install()
    await page.goto(url + ("?sim" if output else ""))
    state = reading(1, 742, age_ms=10000)
    await monitor.reply(state)
    warning, link, plot = map(page.locator, ["#warning", "#connection", "#plot"])
    await expect(warning).to_have_text("Below limit")
    await expect(warning).to_have_text("Stale")  # No new reply.
    await page.get_by_role("button", name="1 min").click()
    await monitor.reply(state)
    await expect(warning).to_have_text("Stale")
    await expect(page.locator("#tempLabel")).to_have_text("Last temperature")
    await expect(page.locator("#rhLabel")).to_have_text("Last humidity")

    # Same conversion and settings identities. None may change under those tokens.
    for change in ({"ppm":760}, {"rh_milli":48000}, {"temp_mc":23000}, {"age_ms":2},
                   {"uptime_ms":state["uptime_ms"]-1, "age_ms":9999}, {"limit":810}):
        await monitor.reply(state | change)
        await expect(link).to_have_text("Reconnecting")
        await expect(page.locator("#ppm")).to_have_text("742")
        await monitor.reply(state)
        await expect(link).to_have_text("Connected")
        await expect(warning).to_have_text("Stale")

    # At exactly 12 seconds the next conversion starts its own segment.
    state = reading(2, 755, uptime_ms=state["uptime_ms"]+120000)
    await monitor.reply(state)
    await expect(page.locator("#tempLabel")).to_have_text("Temperature")
    state.update(sequence=3, uptime_ms=state["uptime_ms"]+12000)
    await monitor.reply(state)
    await expect(plot.locator("circle")).to_have_count(2)
    await monitor.receive()  # GET in flight. The edit must not leave the page.
    await page.fill("#limit", "910")
    await page.click("#save")

    # Headless Chromium keeps both pages visible. Inject only the visibility
    # transition. The screenshot run waits a full minute on the browser clock.
    async def visibility(hidden):
        await page.evaluate("""hidden => {
            Object.defineProperty(document, 'hidden', {value:hidden, configurable:true});
            document.dispatchEvent(new Event('visibilitychange'));
        }""", hidden)

    await visibility(True)
    await expect(link).to_have_text("Paused")
    await expect(page.locator("#result")).to_contain_text("cancelled before sending")
    if output:
        await asyncio.sleep(61)
    else:
        await page.clock.fast_forward(61000)
    await expect(plot).to_have_attribute("aria-label", "No samples in this window")
    check(monitor.requests.empty(), "Hidden page sent a request")
    await visibility(False)
    await expect(link).to_have_text("Refreshing")
    await expect(page.locator("#save")).to_be_disabled()
    await monitor.reply(state)
    await expect(link).to_have_text("Connected")
    await expect(warning).to_have_text("Stale")
    await expect(plot).to_have_attribute("aria-label", "No samples in this window")

    # No close or error, even after the peer receives SET. Wait the real 6 s.
    await page.click("#reset")
    await page.fill("#limit", "900")
    await page.click("#save")
    old = await monitor.receive(f"SET {BOOT} 1 900")
    await expect(page.locator("#result")).to_contain_text("Save reply lost", timeout=9000)
    await expect(warning).to_have_text("Offline")
    await expect(page.locator("#save")).to_be_disabled()
    await monitor.reply(state)  # Even an unchanged revision requires review.
    check(old.closed, "Silent SET socket survived")
    await expect(link).to_have_text("Connected")
    await expect(page.locator("#save")).to_be_disabled()
    await expect(page.locator("#limit")).to_have_value("900")
    await expect(page.locator("#applied")).to_contain_text("1000")
    if output:
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.screenshot(path=output / "room-stale.png", full_page=True)
    await page.click("#reset")
    await expect(page.locator("#limit")).to_have_value("1000")
    await expect(page.locator("#save")).to_be_enabled()
    check(sum(cmd.startswith("SET") for cmd in monitor.commands) == 1, "An edit was replayed")
    # A newer sequence also cannot revive expired points or confirm a save
    # without advancing the limit revision.
    state.update(sequence=4, uptime_ms=state["uptime_ms"]+5000)
    await monitor.reply(state)
    await expect(page.locator("#age")).to_contain_text("#4")
    await expect(plot).to_have_attribute("aria-label", "No samples in this window")
    await page.fill("#limit", "890")
    await page.click("#save")
    await monitor.reply(state | {"result":"saved"}, f"SET {BOOT} 1 890")
    await expect(page.locator("#result")).to_contain_text("Save reply lost")
    await expect(link).to_have_text("Reconnecting")
    print("PASS  Duplicate age, six inconsistent reports, 12 s gap, hidden tab, expired plot, silent SET and invalid save reply")


async def tabs(page, url, monitor, output):
    other = await page.context.new_page()
    state = reading(1, 744)
    await page.goto(url)
    first = await monitor.receive()
    await other.goto(url)
    second = await monitor.receive()
    await asyncio.gather(first.send_json(state), second.send_json(state))
    # Hold both polls so the two drafts start with the same observed revision.
    a, b = await monitor.receive(), await monitor.receive()
    check({a, b} == {first, second}, "Expected one poll from each tab")
    for tab, value in ((page, "900"), (other, "800")):
        await tab.fill("#limit", value)
        await tab.click("#save")
    await second.send_json(state)
    winner = await monitor.receive(f"SET {BOOT} 1 800")
    await first.send_json(state)
    loser = await monitor.receive(f"SET {BOOT} 1 900")
    check(loser is first and winner is second, "Commands sent by the wrong tab")
    state.update(revision=2, limit=800, from_default=False, warning="awaiting")
    await winner.send_json(state | {"result":"saved", "latest":"saved"})
    await loser.send_json(state | {"result":"conflict", "latest":"conflict"})
    await expect(other.locator("#result")).to_have_text("Saved")
    await expect(page.locator("#save")).to_be_disabled()
    await expect(page.locator("#limit")).to_have_value("900")
    await expect(page.locator("#applied")).to_contain_text("800")
    await page.click("#reset")
    await expect(page.locator("#limit")).to_have_value("800")
    print("PASS  Two browser tabs editing the same revision, losing draft retained until review")


async def archive(page, url, monitor, output):
    errors = []
    page.on("pageerror", errors.append)
    await page.set_viewport_size({"width": 320, "height": 700})
    await page.goto(url)
    link, alert = page.locator("#connection"), page.locator("#recorder")
    details = page.locator("#details")

    def detail(name):
        return details.get_by_text(name, exact=True).locator("..").locator("dd")

    # An upload can be held while the sensor and settings still work.
    state = reading(9, 612, outbox="certificate", queued=2, sent=1, dropped=6,
                    failed=1, inbox_full=1, flash_full=3, unavailable=2)
    await monitor.reply(state)
    await expect(alert).to_be_visible()
    await expect(alert).to_have_text("Archive · Certificate rejected")
    await expect(page.locator("#warning")).to_have_text("Below limit")
    await expect(page.locator("#notice")).to_be_empty()
    await expect(page.locator("#save")).to_be_enabled()
    await page.locator("summary").click()
    for name, count in [("Dropped",6), ("Dropped · RAM full",1), ("Dropped · flash full",3),
                        ("Dropped · queue unavailable",2), ("Released",1)]:
        await expect(detail(name)).to_have_text(str(count))
    check(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Archive overflows mobile")

    # Same reading, independent storage and settings faults, then recovery.
    await monitor.reply(state | {"outbox":"storage", "storage_error":-1})
    await expect(alert).to_have_text("Archive · Flash error")
    await expect(page.locator("#notice")).to_contain_text("Settings error")
    await expect(detail("Settings error")).to_have_text("-1")
    state.update(outbox="ready", queued=0, sent=3)
    await monitor.reply(state)
    await expect(alert).to_be_empty()
    await expect(detail("Archive")).to_have_text("Ready")
    await expect(detail("Released")).to_have_text("3")
    await expect(detail("Dropped")).to_have_text("6")

    for i, reason in enumerate(("no_source", "offline", "setup", "transport", "busy",
                                "refused", "bad_reply", "retired", "destination", "unavailable"), 10):
        state.update(sequence=i, uptime_ms=state["uptime_ms"]+5000)
        await monitor.reply(state | {"outbox":reason})
        await expect(page.locator("#age")).to_contain_text(f"#{i} ")
        if reason in ("offline", "transport", "busy", "retired"):
            await expect(alert).to_be_empty()
        else:
            await expect(alert).to_contain_text("Archive ·")

    # Reject partial, unknown or inconsistent reports without replacing the last reading.
    missing = state.copy()
    del missing["flash_full"]
    for bad in [missing, state | {"outbox":"other"}, state | {"unavailable":-1},
                state | {"inbox_full":4294967297}, state | {"flash_full":3.5},
                state | {"dropped":7}, state | {"outbox":"volatile"}]:
        await monitor.reply(bad | {"ppm":815, "sequence":20, "uptime_ms":state["uptime_ms"]+5000})
        await expect(link).to_have_text("Reconnecting")
        await expect(page.locator("#ppm")).to_have_text("612")
        await monitor.reply(state)
        await expect(link).to_have_text("Connected")

    # Profile changes across reboot must remove the durable-only rows.
    await monitor.reply(reading(1, 700, boot="abcde12345678901", outbox="volatile", dropped=1,
                                sent=0, inbox_full=0, flash_full=0, unavailable=0))
    await expect(detail("Archive")).to_have_text("RAM queue")
    await expect(detail("Uploaded")).to_have_text("0")
    await expect(details).not_to_contain_text("Dropped ·")
    await monitor.reply(reading(1, 705, boot="abcde12345678902"))
    await expect(detail("Archive")).to_have_text("Unknown")
    await expect(alert).to_be_empty()
    check(not errors, repr(errors))
    print("PASS  Archive stalls, loss counters, recovery, invalid diagnostics, RAM queue and legacy reports")


async def trial(browser, test, output):
    monitor = Monitor()
    async def index(request):
        body = PAGE.read_bytes()
        if "sim" in request.query:
            body = body.replace(b'<html lang="en">', b'<html lang="en" data-simulated>', 1)
        return web.Response(body=body, content_type="text/html", charset="utf-8")
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", monitor.serve)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        context = await browser.new_context()
        try:
            page = await context.new_page()
            await test(page, f"http://127.0.0.1:{runner.addresses[0][1]}/", monitor, output)
        finally:
            await context.close()
    finally:
        await runner.cleanup()


async def run(output):
    if output:
        output.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        print(f"Headless Chromium {browser.version}", flush=True)
        try:
            async with asyncio.TaskGroup() as tasks:
                for test in (exercise, continuity, tabs, archive):
                    tasks.create_task(trial(browser, test, output))
        finally:
            await browser.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--screens", type=Path, help="Use the longer trace and write PNG files here")
    asyncio.run(run(cli.parse_args().screens))
