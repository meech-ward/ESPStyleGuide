# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.66.1"]
# ///
"""Run two real dashboard tabs across one externally triggered monitor restart."""
import argparse
from ipaddress import IPv4Address

from playwright.sync_api import expect, sync_playwright


def detail(page, key):
    return page.locator("#details").get_by_text(key, exact=True).locator("..").locator("dd")


def status(page):
    expect(page.locator("#connection")).to_have_text("Connected", timeout=15000)
    expect(page.locator("#notice")).to_be_empty()
    boot = detail(page, "Boot ID").text_content()
    revision = int(detail(page, "Limit revision").text_content())
    print(f"boot={boot} revision={revision} {page.locator('#applied').text_content()}", flush=True)
    return boot, revision


def edit(page, value):
    page.locator("#limit").fill(str(value))
    expect(page.locator("#save")).to_be_enabled()


def save(page, value):
    edit(page, value)
    page.locator("#save").click()
    expect(page.locator("#result")).to_have_text("Saved", timeout=9000)
    expect(page.locator("#limit")).to_have_value(str(value))


def check_draft(page, value):
    expect(page.locator("#result")).to_contain_text("Use current", timeout=10000)
    expect(page.locator("#limit")).to_have_value(str(value))
    expect(page.locator("#save")).to_be_disabled()
    print(f"draft={value} save=disabled", flush=True)
    page.locator("#reset").click()


def run(browser, address):
    writes = []
    errors = []

    def sent(frame):
        if frame != "GET":
            writes.append(frame)
            print("sent", frame, flush=True)

    pages = []
    for width in (1250, 390):
        page = browser.new_page(viewport={"width": width, "height": 1070})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("websocket", lambda socket: socket.on("framesent", sent))
        page.goto("http://" + address)
        expect(page.locator("#connection")).to_have_text("Connected", timeout=15000)
        pages.append(page)
    desktop, phone = pages
    boot, revision = status(desktop)
    if status(phone) != (boot, revision):
        raise ValueError("monitor changed while opening tabs")
    original = int(desktop.locator("#limit").input_value())
    target = 925 if original != 925 else 950
    print(f"original={original} target={target}", flush=True)

    edit(phone, 785)
    save(desktop, target)
    check_draft(phone, 785)
    expect(phone.locator("#limit")).to_have_value(str(target))
    drafts = (790, 800)
    for page, draft in zip(pages, drafts):
        if status(page) != (boot, revision + 1):
            raise ValueError("another edit or restart before the planned reset")
        edit(page, draft)
    print("READY restart and reprovision the monitor at the same address", flush=True)
    for page in pages:
        expect(detail(page, "Boot ID")).not_to_have_text(boot, timeout=180000)
    new_boot, new_revision = status(desktop)
    if new_boot == boot or new_revision != 1 or status(phone) != (new_boot, 1):
        raise ValueError("expected a single new boot with revision one")
    for page, draft in zip(pages, drafts):
        expect(page.locator("#applied")).to_have_text(f"In use · {target} ppm")
        check_draft(page, draft)
        expect(page.locator("#limit")).to_have_value(str(target))

    save(phone, original)
    expect(desktop.locator("#limit")).to_have_value(str(original), timeout=10000)
    if status(desktop) != (new_boot, 2) or status(phone) != (new_boot, 2):
        raise ValueError("unexpected version after restoring the limit")
    if errors or writes != [f"SET {boot} {revision} {target}", f"SET {new_boot} 1 {original}"]:
        raise ValueError(f"unexpected writes or page errors: {writes}, {errors}")
    print(f"PASS  Two saves, three stale drafts, restored limit={original}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=IPv4Address)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--write", action="store_true", help="persist changes to the test monitor")
    args = parser.parse_args()
    if not args.write or not 1 <= args.port <= 65535:
        parser.error("select a test port and pass --write to change the limit on a dedicated monitor")
    with sync_playwright() as engine:
        with engine.chromium.launch() as browser:
            print("Chromium", browser.version)
            run(browser, f"{args.host}:{args.port}")
