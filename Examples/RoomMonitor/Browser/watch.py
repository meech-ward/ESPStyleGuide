# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.66.1"]
# ///
"""Log changing dashboard values from two real browser views, without editing."""
import argparse
from ipaddress import IPv4Address
import json
from time import monotonic

from playwright.sync_api import expect, sync_playwright


def watch(browser, address, seconds):
    errors = []
    pages, last = {}, {}
    for width in (1250, 390):
        page = browser.new_page(viewport={"width": width, "height": 1070})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://" + address)
        expect(page.locator("#connection")).to_have_text("Connected", timeout=15000)
        pages[width] = page
    start = monotonic()
    while monotonic() - start < seconds:
        for width, page in pages.items():
            # Read the rendered fields together. The page can receive another
            # WebSocket reply between two separate automation calls.
            view = page.evaluate("""() => {
                const text = id => document.getElementById(id).textContent;
                const details = Object.fromEntries(Array.from(
                    document.querySelectorAll('#details div'),
                    el => [el.firstChild.textContent, el.lastChild.textContent]));
                return {boot: details['Boot ID'], revision: details['Limit revision'],
                        status: text('connection'), reading: text('age').split('·')[0].trim(),
                        ppm: text('ppm'), temperature: text('temp'), humidity: text('rh')};
            }""")
            if last.get(width) != view:
                print(json.dumps(dict(width=width, **view), separators=(",", ":")), flush=True)
                last[width] = view
        if errors:
            raise ValueError(f"dashboard errors: {errors}")
        pages[390].wait_for_timeout(300)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=IPv4Address)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--seconds", type=int, default=320)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.seconds < 1:
        parser.error("select a valid port and positive observation interval")
    with sync_playwright() as engine:
        with engine.chromium.launch() as browser:
            watch(browser, f"{args.host}:{args.port}", args.seconds)
