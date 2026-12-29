# Compare the three USB captures

Start with [the original seven trials](Bench.md) or [the seven retry and outage trials](Retry.md). Run [report.py](report.py) on the build host with Python 3.9 or later. The script reads files only. Keep each raw capture private and use plain firmware rows without terminal timestamps or color codes. From the workspace root, give it one [monitor boot](../README.md#capture-a-complete-boot), the panel log and optionally the [S3 console](../Central/README.md) log.

```sh
python3 -B Examples/RoomMonitor/Trial/report.py monitor.log panel.log --central sense.log
python3 -B Examples/RoomMonitor/Trial/test_report.py
```

Omit `panel.log` to summarize timings before the display joins. Keep the monitor's `ROOM boot=` header and a consecutive series of `ROOM seq=` rows. Use the [archive comparison](../Archive/README.md#account-for-one-boot) separately for image identity, stored values and receipt counts.

## Replay the recorded bench runs

Run `python3 -B Examples/RoomMonitor/Trial/replay.py` offline. [Replay](replay.py) rebuilds a temporary SQLite database from the receiver's CSV, checks the [archive prefix](../Archive/reconcile.py) through the saved `/api` sequence, then compares the full monitor and display captures by boot and sequence. Each `expected.json` records the observations and a checksum of the inputs used for that run. The [BLE checks](ble.py) compare the S3’s acknowledged writes against the C6 callback outcomes. Each regular read has monitor sequence annotations immediately before and after the console command. They constrain which readings are possible even though the GATT value has no sequence field. The mixed replay also checks the offline refusal, the unarmed read at reconnect and the fresh read required before another edit. The [browser comparison](views.py) checks the actual strings rendered in each viewport. Use `--show steady` to inspect the recomputed figures.

| Capture | Receiver evidence through | Monitor USB through | Panel evidence for that boot |
| --- | ---: | ---: | --- |
| [Warm](warm/expected.json) | 26 | 38 | 24–38 matched, 39–41 past USB |
| [Steady](steady/expected.json) | 70 | 81 | 1–81 matched except 70, 82–83 past USB |
| [Pressure](pressure/expected.json) | 82 | 89 | 80 live matches. A profile change left 2–8 uncovered. 63 and 87 were also absent |
| [Restore](restore/expected.json) | 26 | 30 | 28 live matches. The panel capture break includes 28–29 |
| [Rotation](rotation/expected.json) | 21 | 25 | 1–24 matched, USB continued one reading longer |
| [Clean](clean/expected.json) | 72 | 75 | Both browser contexts saw 3–71. The first panel file for this boot shows 4–74 |
| [Mixed](mixed/expected.json) | 74 | 82 | Panel saw 1–79. Both Chromium views saw 4–74 except 21. All 61 regular S3 reads were consistent with their USB windows |

The [client transcript checks](test_competing_edits.py) run separately in the Room Monitor host suite. They compare the browser drafts, conflicting writes, saved limit after restart and both writer orders with the device history. Warm USB ends at 38. For 39–41 the test compares both tabs’ ppm with the live panel values recorded in the next capture. There is no matching monitor USB sample for those three IDs. The clean browser run has no competing writes.

The [second panel file](steady/panel.txt) starts during the warm boot and ends one reading into the next boot after steady. Replay reads files in capture order and assigns nonempty views to the boot in each row. Repeated views count toward row totals. `offline_to_live` counts adjacent state transitions. A capture break or the deliberate switch between panel builds can leave some IDs outside the overlap. The final steady enqueue at 81 and the final mixed enqueue at 82 have no worker results in the captures. Only the snapshot prefix has an independent storage check.

For another trial, give [export.py](export.py) a common path prefix such as `work/bench/room-live/next` for private `.monitor`, `.panel`, `.snapshot` and standalone `.db` files after capture stops. Use a consistent SQLite backup with all writes included. For a browser or BLE trial, add the optional `.views` and `.central` files with the same prefix. The exporter creates a fresh folder, replaces each monitor IP address with `WIFI lease`, keeps display and timing rows and selects only this boot's receiver values through the snapshot. Inspect the files, run `replay.py --show next` and check the figures against the captures before saving the JSON as `next/expected.json`. Append the name to `RUNS` in capture order. Verify the selected monitor ELF against the build. Replay includes browser and console files when present. Only the mixed trial requires this exact sequence of BLE edits and bracketed reads.

### Replay a retry or outage trial

Use `python3 -B Examples/RoomMonitor/Trial/replay.py --show empty-busy` for the four skipped retries or `--show outage` for the two BLE saves. [The worker check](workers.py) compares each decision to the waiting count, timings, terminal result, [receiver effects](empty-busy/server.txt) and stored rows. [The outage check](outage.py) aligns Wi-Fi events, S3 command windows, edit results and the retained panel view.

These seven runs have independent capture windows. Use `export.py --paired work/bench/room-live/NAME` with the additional `.server` log. Keep receiver events through the snapshot, and only complete panel views carrying the current boot ID. The first backlog display line had a clipped prefix. The exporter uses the final complete view on that line. This selection cannot measure the interval before the first matching view or count unrelated boots. Register a new paired capture and its verified ELF in `PAIRED` before using `--show`. The checks encode each experiment’s expected fault and recovery. Adapt those expectations explicitly for a different fault or window.

## Which readings reached the display?

Use `./Examples/AirDisplay/build.sh panel-trace` with the SDK active. The ordinary SPI panel log omits the sensor's boot and readings. Its all-zero hash is a placeholder. The [trace profile](../../AirDisplay/main/main.cpp) adds the sample in the rendered view, including retained values after a failed request. This checks what the firmware rendered. Checking light, colors or alignment requires a look at the screen.

- Each matching boot and sequence must agree on ppm, temperature and humidity, even on a redraw. A repeated ppm can belong to a new sequence. [watch.py](../Browser/watch.py) records two Chromium views for comparison with [the firmware’s measurements](views.py). The browser rounds temperature and humidity to one decimal, the USB display trace keeps the integer thousandths. An empty view has sequence zero.
- `distinct_matched` counts unique IDs observed in both captures. `distinct_live` counts those seen at least once as `LIVE`. `matched_never_live` identifies readings seen only in a historical or fault state. A retained sample during `OFFLINE` does not establish a successful poll.
- `unseen_inside` lists monitor IDs absent between the first and last shared IDs. The monitor counts and panel ID lists before and after this interval describe unequal capture windows. Neither a skipped ID nor a skipped poll number explains the cause. The display reads only the latest sample, its update queue holds one view, and USB capture can miss a row.
- State totals count log rows, including taps and timer redraws. A repeated poll can cross from `LIVE` to `STALE` at 12 seconds without a new HTTP response. A replacement HTTP client can start its poll counter at one. A counter restart alone cannot identify a device reboot.

By default another sensor boot in the display log stops the comparison. If the panel stayed connected across a deliberate monitor restart, use `--allow-other-boots` with each monitor file in turn. The report counts other boots' nonempty rows separately. It requires at least one shared reading when given a panel file.

## Where did an edit spend time?

The C6 logs [BLE service time](../main/ble.cpp) and [web command time](../main/web.cpp) through the synchronous setting decision, before sending a reply. Keep saves and conflicts separate. The [S3](../Central/main/central.cpp) measures a read or write through the GATT callback. The report summarizes microseconds by ATT status or web result and uses nearest rank for p95. A small set's p95 can be its maximum.

Use only the console interval for this monitor boot. Its reads include a boot ID and ppm but no conversion sequence. Writes have an ATT code and elapsed time without a boot or command ID. Compare the distributions independently. A missing acknowledgement can leave different counts, so subtracting adjacent times cannot isolate radio latency. A failed stage without a round trip contributes only a failure count.

[Tests](test_report.py) use the [simulated application trace](../results/app.txt) and synthetic reader rows. They exercise partial windows, conflicting values, offline redraws, new polls after reconnect and timing groups.
