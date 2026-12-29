# Room Monitor on the bench

**An upload timeout left a committed row. A full queue left no row at all.** The display, recorder and browser each need a different answer to the question “did we miss a reading?”

The three station drops in these runs occurred with an idle uploader. [The follow-up trials](Retry.md) disconnected with work outstanding, held the station offline during BLE edits and compared two retry policies.

On 21 December 2026 the monitor ran on a 4 MB XIAO ESP32-C6 with the SCD40 breakout on D4/D5. A second 4 MB XIAO ESP32-C6 drove the Seeed round touch display over SPI. Both C6 hosts reported C6FH4 revision 0.1. The BLE console ran on the 8 MB XIAO ESP32-S3 previously used with the Meshtastic kit. Its profile is named `sense` for the 8 MB flash layout. No sub-GHz radio or camera was used. The test Pi ran the Wi-Fi access point and HTTPS receiver with SQLite. The browsers reached the monitor via a local port forward. Measurements are from this bench. The sensor values have not been calibrated.

The [first build record](clients/images.txt) covers the monitor, S3 USB console and original panel trace. The [second display image](clients/timing-image.txt) adds a timing experiment. The [rebuilt trace](clients/final-images.txt) includes the source changes for the timing experiment with that switch off. Its size stayed the same and its ELF digest changed. The monitor and S3 images stayed fixed. The C6 monitor used the Pi receiver's temporary public CA. No credential, raw database or station address is needed to [replay the readings](README.md).

## Which readings survived?

Each row below ends at its own idle HTTP snapshot. USB capture continued after that point. A confirmation means a matching receipt on the C6 and a matching row in SQLite. “Stored only” means no usable receipt on the device. “Absent” counts admitted jobs missing from the database. The final two columns count readings refused before delivery.

| Trial | Readings | Confirmed | Stored only | Absent | No destination | Full queue |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Lost reply, receiver stopped](warm/monitor.txt) | 26 | 18 | 0 | 7 | 1 | 0 |
| [Wi-Fi drop, database locked](steady/monitor.txt) | 70 | 65 | 0 | 4 | 1 | 0 |
| [Slow receipts](pressure/monitor.txt) | 82 | 65 | 10 | 0 | 1 | 6 |
| [Restore after flash save](restore/monitor.txt) | 26 | 25 | 0 | 0 | 1 | 0 |
| [Different certificate issuer](rotation/monitor.txt) | 21 | 13 | 0 | 7 | 1 | 0 |
| [Uninterrupted baseline](clean/monitor.txt) | 72 | 71 | 0 | 0 | 1 | 0 |
| [BLE, web, panel and recorder](mixed/monitor.txt) | 74 | 67 | 0 | 6 | 1 | 0 |
| **Across snapshots** | **371** | **324** | **10** | **24** | **7** | **6** |

The receiver held 334 rows. The C6 had confirmation for 324. These totals account for every reading through the seven snapshots. The runs deliberately injected different failures, so the combined figures cannot predict a field delivery rate.

[Before clock and network setup](clients/before-clock.txt) the sensor delivered five conversions in 24.265 s. On the networked boots, the first conversion preceded destination selection. It did not enter a queue for later upload. Put provisioning ahead of sampling or provide a durable outbox if this loss matters.

1. **A missing reply.** The receiver [committed 2, dropped its reply and accepted the identical retry](clients/first.server.txt). One row survived. Stopping the process after 8 left 9–15 absent. The same database received 16. During the outage [16 comparisons](clients/warm.observed.txt) covered six identities across the HTTP status, panel endpoint and WebSocket.
2. **An unavailable store.** After 17 acknowledged jobs, the USB runner requested a station disconnect. It saw another lease and a new confirmation. A separate SQLite connection then held `BEGIN IMMEDIATE` for 18 s and rolled back without writing. The receiver returned 503 on lock timeout. The worker exhausted one retry each for 24–27, then confirmed 28. Its longest job took 3.681 s. The longest conversion interval was 4.904 s.
3. **A slow reply.** With [`--slow-start`](../Archive/README.md#reproduce-a-full-queue), the Pi committed and [recognized a repeat](clients/slow-start.txt) for each of 2–10 and 12. On the C6 all ten jobs ended in transport failure. [The counters](clients/pressure.queue.txt) reached five outstanding jobs. With the worker occupied and four copies waiting, the sampler refused 11, 13, 15, 17, 19 and 21. The next admitted job after 12 was 14. It received a receipt. By 22 the queue had drained.
4. **A mismatched certificate.** A new test identity used the same server name with a different issuing CA. The monitor reported certificate failure on 2–8. The snapshot showed zero retries and the database had none of those rows. Restoring the original identity without changing the firmware or station produced a matching receipt on 9. The panel still saw the measurements in the failed interval.

To distinguish the two groups of failed jobs, retain the identity and check the receiver. Use the same boot, sequence, acquisition time and payload on a retry. Increasing queue depth would delay the first refusal and consume RAM. It cannot guarantee delivery under sustained overload.

## What does an uninterrupted run look like?

With no deliberate failures or edits, both [Chromium views](clean/views.jsonl) showed every reading from 3 through 71. The [panel](clean/panel.txt) showed 4–74 live. The [receiver](clean/readings.csv) confirmed 2–72 through the snapshot with zero retries. That gives 68 consecutive IDs shared by all four readers. Each client started and stopped at a different time. A brief OFFLINE redraw can coexist with complete coverage when the next poll succeeds before another conversion.

## Can a stale tab overwrite a new boot?

[Two independent WebSockets](clients/warm.edits.txt) read the same revision. Saving zero disabled the warning. The competing 5,000 ppm write conflicted. Changing to 400 ppm left the warning awaiting the next conversion. Sequences 7 and 8 made it pending then active. The client restored the original numeric limit of 1,000. [The same exercise](clients/pressure.edits.txt) succeeded with the queue full. Conversion 13 advanced the warning even though it was never archived.

The [two Chromium views](clients/drafts.txt) retained drafts of 790 and 800 ppm when the C6 restarted. Both disabled Save. Both reported reconnecting during the later station drop. The corresponding [390-pixel view](clients/restarted.png) is a headless browser with a narrow viewport. A separate [WebSocket edit](clients/pressure.conflict.txt) sent the old boot and revision one to a new boot also at revision one. The service returned conflict and kept 1,000.

For [a second experiment](clients/restore.txt) the desktop view saved 925 ppm. After the USB reset the C6’s first measurement used 925 at revision one. Both drafts stayed visible and lost their permission to write. Only after selecting **Use current** did the narrow view save 1,000 at revision two. Chromium observed exactly those two SET frames.

## Which writer wins?

First test the S3 without waiting for the network. During [a separate monitor boot](clients/early-monitor.txt) the C6 delivered nine conversions before anyone supplied the clock. The [BLE console](clients/early-console.txt) changed 1,000 to 900 ppm. The service took 2.600 ms. The S3 measured 26.084 ms through the GATT confirmation.

Restarting the C6 with a read outstanding gave the [S3](mixed/console.txt) a disconnect and an automatic reconnect. The first read had the new boot, revision one, the persisted 900 ppm and no measurement yet. It had `armed=0`. An attempted `SET 899` stopped on the S3. Only an explicit `READ` arms one edit.

| Action | Result visible to both writers |
| --- | --- |
| [Web saves 1,100](clients/web-first.txt) after the S3 reads 900 | Revision 2. The stale BLE write of 1,150 returned ATT 129. The next read showed 1,100 and conflict |
| S3 reads again and submits 399 | ATT 128. The limit stayed at 1,100. Another write without a new read was refused locally |
| [BLE saves 400](clients/ble-first.txt) while the WebSocket holds revision 2 | Revision 3. The web request for 700 conflicted. BLE reported 400 and the conflict, then pending and active on fresh conversions |
| BLE disables the warning then restores 1,000 | The console observed disabled at revision 4 and awaiting at 5 |

Try the [two orders](../Host/README.md#use-the-ble-console-as-the-other-writer) while sampling and uploading. In the mixed run the three accepted BLE edits occupied the C6 callback for 6.514, 12.784 and 11.161 ms. The S3 measured 23.207, 54.982 and 52.046 ms for those writes. The conflict occupied the service for 0.124 ms but took 61.013 ms at the S3. A fast decision alone does not predict reply time.

The deliberate Wi-Fi disconnect followed upload 21. [Both browser views](mixed/views.jsonl) displayed 20 as historical and resumed at 22. The panel showed 21 live and SQLite stored it. The S3 read 598 ppm while the monitor USB log was at 21. No BLE disconnect was logged across the station interruption. The console's 20-byte read has no sequence field. `BEFORE` and `AFTER` are the latest USB sequence observed by the host on each side of the command. A matching ppm within that interval establishes consistency only. It cannot establish exactly which conversion the GATT callback copied, or whether the radio exchange occurred before Wi-Fi returned.

In [the mixed capture](mixed/expected.json), both browser contexts saw 70 of the 71 IDs from 4–74. The round panel showed 1–79 live, including all six readings the recorder missed while stopped at 29–34. The C6 confirmed 35 after the receiver restarted. Through 74 the longest interval between sensor conversions was 4.911 s, compared with 4.910 s in the uninterrupted baseline. Internal heap reached 183,368 bytes free compared with 189,024. The sampler, archive and HTTP stack observations were 4,028, 4,244 and 4,648 bytes. Different boot workloads prevent attributing the heap difference to BLE alone.

The S3 made 72 successful reads including automatic ones. Median round-trip time was 33.27 ms, p95 72.04 ms and maximum 76.76 ms. All 61 regular reads from 17–77 agreed with the corresponding monitor windows. An explicit disconnect then blocked a write of 1,500. Reconnecting read 1,000 unarmed. Another attempted write stopped at `SET needs=READ`. The subsequent explicit read confirmed the applied limit remained 1,000. The console finished disconnected.

## When did the display lose contact?

The [panel stayed on](steady/panel.txt) through the monitor restart. On the steady boot, **80 of 81** captured conversions appeared live with matching boot, sequence, CO₂, temperature and humidity. Only 70 was skipped. The recorder confirmed 70. Conversely, readings 24–27 appeared on the panel while absent from the database. An HTTP poll asks for the latest reading. It has no history cursor.

The first display profile reported OFFLINE both while two browser tabs were polling and after they closed. The transport logs included connection and response timeouts. The signal reading on the panel at the start of that capture was −74 dBm. These observations do not identify why a particular request timed out.

### Compare two timeout settings

[The second panel image](clients/timing-image.txt) used the same worker. It chose 1,200, 2,000, 2,000 and 1,200 ms in that order, repeating for each four fresh TCP connections. Of 274 completed polls, [the comparison](timing.py) uses 272 in complete blocks. It compares the first reported view for each poll with the fetch outcome. A timer redraw is never a new request.

| I/O timeout | Valid replies | OFFLINE | Median successful fetch | p95 | Longest success |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1,200 ms | 130/136 | 6 | 246 ms | 532 ms | 980 ms |
| 2,000 ms | 134/136 | 2 | 249.5 ms | 743 ms | 1,870 ms |

Run `python3 -B Examples/RoomMonitor/Trial/timing.py Examples/RoomMonitor/Trial/pressure/panel.txt` from the repository root. Four successful fetches in the longer group took over 1,200 ms. This is total time through the body check. It does not establish that any one I/O operation exceeded the shorter timeout. Each request saw different conditions. Two seconds also delays reporting an unresponsive peer. Keep the ordinary profile at 1,200 ms and measure the tradeoff on the intended link. The [delayed-body experiment](../../AirDisplay/README.md) explains why the configured timeout cannot bound overall age.

## What did keeping flash writes synchronous cost?

Across nine successful WebSocket saves the C6 spent 1.709–12.520 ms in the command path, with a median of 8.580 ms. The four conflicts took 0.213–0.230 ms. These are service times before the reply. Browser round trips also include the network and, here, an SSH forward. Each successful command occupied the HTTP server task while saving. This small sample supports keeping the simpler path for occasional edits. It gives no latency guarantee for a flash erase or a BLE callback.

During the [slow run](pressure/monitor.txt) the longest archive job through 82 was 9.519 s, excluding queue wait. No conversion interval through 82 exceeded 4.911 s. The lowest sampler and worker stack observations were 4,060 and 4,244 bytes respectively. The HTTP task reported 4,648 bytes at the snapshot. The internal heap low point was 188,988 bytes. Keep measurement on each task separately. None of those values measures a contiguous allocation or establishes a safe stack reduction.

## Repeat the trial

1. Follow [board preparation](../README.md#prepare-the-boards) with `panel-trace` and [start the receiver](../Archive/README.md#bring-up-the-private-pi-receiver) with `--lose-first-ack`. Start a [continuous capture](../README.md#capture-a-complete-boot) and give the panel the monitor's address. Run [the two writers](../Host/README.md), then stop only the test receiver. Restart it on the same file after several failed jobs. Run [the observer](../README.md#compare-three-readers) during recovery.
2. With a fresh boot and ordinary receiver, use `--drop-after 17`. After recovery hold a write reservation on the **dedicated test database only**. For example, open it in a second SQLite session, run `BEGIN IMMEDIATE`, wait 18 seconds, then run `ROLLBACK`. A new job can start partway through the pause. The count of failed jobs depends on timing.
3. Start the receiver with `--slow-start`. Start a new boot, collect the panel with `panel-timing`, and run the two writers when the backlog grows. Allow the worker to drain. Finish with the ordinary receiver and [the browser restart check](../Browser/README.md#keep-two-drafts-across-a-restart).
4. For the issuer test, use [identity.py](../Archive/identity.py) in a new private directory on the test Pi and start the receiver with that directory. Keep the firmware and its embedded CA fixed. After several readings, restart the receiver with the original identity and same database.
5. For the mixed trial, [start the S3](../Central/README.md) and save 900 before clock setup. Leave it connected after `READ`. Reboot the monitor with `--drop-after 20`, exercise the two writers, then read regularly from the S3 with both Chromium views and the panel running. Stop just the Pi test receiver for roughly 30 seconds after the station reconnects. Restart the receiver on the same database. Finally disconnect and reconnect the S3.
6. During **each** capture, collect an [idle snapshot and database backup](../Archive/README.md#account-for-one-boot). Compare that prefix with USB. Preserve the complete capture separately. A final queued reading can still be in flight when USB capture stops.

This trial measures firmware decisions, reported timings and stored values. It cannot check emitted pixels, sensor accuracy, a missing sensor after a good reading, physical power loss during flash writes or authorization of writers.
