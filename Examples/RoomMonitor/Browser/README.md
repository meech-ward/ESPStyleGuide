# Does the browser show the right reading?

Run the [actual embedded page](../main/index.html) in a fresh headless Chromium profile against the [loopback fixture](check.py). The fixture supplies sensor reports and storage results, controls when each peer replies and simulates a tab changing visibility. Chromium handles the WebSockets, timers, form, SVG and DOM. The page has no external runtime dependencies.

From the workspace root with Python 3.11+ and uv, install the matching browser once if needed. The test pins Playwright and aiohttp.

```sh
uv run --no-project --with playwright==1.66.1 -- playwright install chromium --only-shell
uv run --script Examples/RoomMonitor/Browser/check.py
uv run --script Examples/RoomMonitor/Browser/check.py --screens work/room-build
```

The screenshot run uses a longer trace and writes five PNGs, including a stale reading after a lost save reply. It also checks the host preview marker and unavailable memory fields by setting the root attribute `data-simulated`. It takes roughly 90 seconds. The sensor clock advances five seconds per conversion in the main trace while the page requests one snapshot per second. All measurements are synthetic.

## Follow a stale edit

1. The monitor starts with a 1,000 ppm limit. A local edit asks for 950 while a poll is pending. Hold that poll open and check that no write starts yet.
2. A BLE edit applies 800 before the poll returns. The draft keeps the original boot and revision. The page refuses to overwrite the new setting. **Use current** loads 800.
3. Two different 846 ppm conversions trigger a warning. A second view of the first conversion leaves it pending. The monitor makes that decision. The browser renders the supplied state.
4. Saving 900 returns an uncertain result. The page shows the applied 800 and the persistence warning, even after a later rejection. Set to off and confirm with **Save limit** to send zero.
5. Force a sensor fault, then a stale reading and an invalid reply. Delay the next connection's first reply until the client replaces it. Restart with sequence one. Check that the old trend disappears.
6. Lose a save confirmation and return the newly applied limit on the next poll. The page still reports a lost reply. Check the log for duplicate writes.

## A connected page can have stale data

Two additional fixtures run on separate loopback ports.

- **Freshness.** Hold a reply until a ten-second-old sample becomes stale at 12 seconds. A duplicate must leave it stale. Change one of six fields at a time under an existing identity, including the acquisition time implied by uptime minus age. Each inconsistent report must retire the connection and preserve the last accepted values.
- **A paused tab.** Hide the page with a save queued behind a poll. The unsent edit must be cancelled. The short run advances the browser clock by 61 seconds. The screenshot run waits 61 real seconds. The one-minute plot must empty and stay empty after both a duplicate and a delayed new sequence. Headless Chromium keeps pages visible, so the fixture sets `document.hidden` and dispatches `visibilitychange`.
- **A silent peer.** Receive a save request and neither reply nor close the socket. After the six-second deadline, verify that the browser reconnects with a read. Even if the revision is unchanged, the user must select **Use current** before another edit. A claimed success without a revision advance also leaves the save unconfirmed.
- **Two tabs.** Hold one poll from each tab and queue two edits on the same revision. Release each poll in turn and return one success and one conflict. The losing tab must keep its draft separate from the applied limit until the user selects **Use current**.

## Result and scope

Both runs passed on 21 December 2026 with headless Chromium 161.0.8219.4. The main trace used four connections and exactly three save requests. The separate silent peer received one save through timeout and reconnect. The two-tab fixture observed each tab send its own edit against revision one. The screenshots cover widths of 320, 375, 390 and 1,360 CSS pixels.

The plot holds up to 72 distinct samples seen by this tab during one boot. A missing sequence or a gap of at least 12 seconds starts a new line. No history is fetched. Each reading uses the device’s acquisition time. Between replies the browser advances its estimate of monitor uptime using its monotonic clock. Within one boot, a late reply cannot move that estimate backwards or restore expired points.

Unknown transit delay, clock drift and laptop sleep can affect the estimate. The [C6 run](../Trial/Bench.md#can-a-stale-tab-overwrite-a-new-boot) adds Wi-Fi interruption and persistent flash. Background scheduling on a real phone remains a separate test.

## Compare rendered measurements with USB

```sh
uv run --script Examples/RoomMonitor/Browser/watch.py 127.0.0.1 --port 8080 --seconds 320 > views.jsonl
```

This read-only observer opens the actual page in two independent Chromium contexts. Once the first sample is available, it records the text a user sees at 1,250 and 390 CSS pixels each time a field changes. Start it after sampling begins. [The comparison](../Trial/views.py) checks boot, sequence, revision, displayed ppm and one-decimal temperature and humidity against [the monitor capture](../README.md#capture-a-complete-boot). Each interval can miss a short-lived state. A repeated reading shown during reconnect counts as historical.

## Keep two drafts across a restart

Install the same Chromium build as above. Run the first command against the host service to practice the whole procedure with a simulated reboot. The second command **persists settings** on a dedicated test monitor. Use the isolated test network or a loopback forward to it. Substitute the actual address and port.

```sh
uv run --script Examples/RoomMonitor/Browser/test_restart.py
uv run --script Examples/RoomMonitor/Browser/restart.py 127.0.0.1 --port 8080 --write
```

Wait for `READY`. Restart and [reprovision the monitor](../README.md#capture-a-complete-boot) at the same address within three minutes. Keep other editors idle. Two independent browser contexts load the device's own page. One saves 925 ppm (950 if it already held 925). The other must reject its stale draft. Both prepare new drafts. After the reboot both must show the saved value at revision one and block their old drafts. The narrow view then restores the original numeric limit. The client checks that exactly two writes went out. A default becomes an explicit setting. On a lost reply or failed test, inspect the monitor before doing anything else.
