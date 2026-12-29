# Did the outbox survive a restart?

**The 4 MB XIAO C6 kept all 127 SCD40 readings acquired during a ten-minute Wi-Fi interruption.** The Pi stored each of the 165 conversions in the full capture once. An intentional missing receipt caused one identical repeat. [Replay the recorded runs](../README.md#run-the-checks) without signing in to the bench.

Across [six complete trials](suite.py), the Pi held 266 distinct conversions from nine boots. That count includes only captured conversions. A board cannot report how many measurements the sensor might have made during a reset.

### While the recorder caught up

[Monitor USB](results/long/01.txt) · [Pi log](results/long/server.txt) · [SQLite rows](results/long/readings.csv) · [Queue counts](results/long/expected.json) · [Timing and clients](results/long/views.json)

- After the fifth confirmed upload the station deferred retry for 600 seconds. Saves 6–132 brought the outbox from empty to 127 of 3,969 slots. The last of these left flash about 85–95 seconds after the new lease. The queue emptied at 154, about 99–109 seconds after the lease, including 22 new arrivals. These are brackets from neighboring conversion timestamps in USB order. The lease and release rows have no timestamps.
- The [round display](results/long/panel.txt) held reading 4, aged it to 607 seconds and resumed on 132. A display of current state should skip stale history. The [S3 console](results/long/console.txt) changed 1,000 to 900 ppm while offline and restored 1,000 while draining. The two edits took 29.709 and 18.434 ms round trip. The C6 spent 11.010 and 4.787 ms servicing them. The BLE read reply has no sequence. USB observations bracket each command.
- The [observer](../../RoomMonitor/Host/observe.py) passed [90 checks](results/long/web.txt) of HTTP snapshots, the panel endpoint and WebSocket replies over 23 sample identities. It started after rejoin and stopped before the drain completed. It covered 132–154 with the released count going from 9 to 149. It saw revision 3 awaiting a new sample, then normal. The saved summaries preserve the comparison verdicts and counts. Raw HTTP bodies are absent.
- The longest interval between conversions was 4.910 seconds. Median local save took 570 µs. The slowest took 57.406 ms at reading 118. The minimum observed free stack in bytes was 4,052 on the sampler, 2,876 on storage and 4,100 on upload. The lowest reported internal heap was 182,044 bytes. Keep the task budgets until other faults have been exercised.

Two details matter when sizing another app.

- Median saves took 569 µs during the outage and 703 µs outside it. Releases took 6.394 ms at the median, 10.354 ms at p95 and 12.084 ms at worst. The [isolated flash test](../Comparison/README.md) averaged below one millisecond per release. The load and statistics differ. Use the integrated costs to budget this app. [Measure task delays](../Pacing/README.md) when investigating the difference. USB rows from separate tasks can interleave. The upload and release steps for successive heads serialize, so their combined measured time of 107.43 seconds also constrains the recovery estimate.
- From the first live 132 to the final 165, the panel reported six offline polls among 120 distinct polls. Seven redraws showed that state. The [loaded reset](results/loaded/panel.txt) had three consecutive offline polls around reset and four other offline polls. These rows establish what the display showed. They do not establish whether a timeout, a lost connection or another HTTP error caused it.

The [client checker](views.py) verifies the hold, USB and BLE edit windows, panel, web summaries and file digests. Run `python3 -B Examples/OfflineStorage/Delivery/views.py --show` from the workspace root. The [negative tests](test_long.py) alter the evidence in memory.

### Reproduce each interruption

Use the [durable build](#run-the-durable-build) and the capture command with its build path. Substitute the options in each row, including the longer overall deadline. For a fresh run, inspect the boot digest and **verify that the first `STORE ready` reports depth zero**. When changing the receiver mode, allow the previous boot to drain before resetting the board. If the check times out, start a separate recovery capture.

| Evidence | Receiver option or action | Additional room options | Observation |
| --- | --- | --- | --- |
| [Long hold](results/long/expected.json) | `--lose-first-ack` | `--drop-after 5 --hold --drain-after 165 --seconds 1000` | One repeat, all 165 stored |
| [Interrupted PUT](results/interrupted/expected.json) | `--pause-at 3` | `--restart-at 3 --drain-after 6 --seconds 100` | First boot logged two receipts. The [receiver](results/interrupted/server.txt) saw 3 twice. Both boots together produced nine rows |
| [Restart offline](results/restart/expected.json) | Ordinary responses | `--drop-after 3 --hold --restart-at 9 --drain-after 6 --seconds 145` | Reopened with six pending. The new boot saved six of its own and released twelve |
| [Recorder stopped](results/recorder/expected.json) | Stop the recorder after release 2. Start it against the same database after save 15 | `--drain-after 24 --seconds 184` | Eight transport failures on 3. Peak depth 13. All 24 stored on one Wi-Fi lease |
| [HTTP refusals](results/refused/expected.json) | `--busy-start` | `--drain-after 20 --seconds 165` | Twelve 503s before commit. Peak depth six. All 20 stored |
| [Restart under load](results/loaded/expected.json) | `--busy-start` | `--restart-at 10 --drain-after 21 --seconds 210` | 22 refusals. The second boot recovered four and drained at 23. All 33 stored |

In the loaded reset, [the server](results/loaded/server.txt) first refused reading 7, then stored it and saw it again after reboot. The [panel trace](results/loaded/panel.txt) covers the first live view through the first live 4 on the second boot. The panel retained 10 while offline and switched to 1 as soon as it saw the new boot. Its first new 1 was already live while the uploader worked through the previous boot.

The reset runner waits 1.6 s after the target save, then pulses USB reset without removing power. It observes the second boot, provisions it again, and waits for a new-boot release at or beyond the drain target with an empty queue. In the offline restart, the ten-minute hold ends at reset. The [busy recorder](../../RoomMonitor/Archive/serve.py) waits 2.2 s on each attempt for sequences 1–12 and refuses each identity once. In the stopped-recorder trial concatenate both server logs in order.

The [long hold image list](results/long/images.txt) identifies the trace panel from the preceding experiment. A later build after the shared Wi-Fi change had the same application size and a different panel digest. We flashed that [rebuilt panel](../../RoomMonitor/results/durable-images.txt) for the refusal and loaded reset trials. All trials used the same monitor firmware. The S3 participated in the long hold.

An exploratory refusal run started with three readings from the previous boot because the warm-up check timed out. The monitor released those first. An incomplete previous boot capture prevents a complete reconciliation. We excluded that run from the totals and repeated the test from empty.

## Reconcile the receiver

Use [the offline checker](replay.py) to account for a complete interval, from an empty outbox until every recorded conversion has a matching receipt and a durable release. A restart inside that interval can leave work pending. A new boot can produce another reading numbered 1 while the uploader is still sending the previous boot's 1.

From the repository root, set `trial` to the capture directory. Python 3.9 or later is sufficient. These commands use local files only.

```sh
python3 -B Examples/OfflineStorage/Delivery/test_replay.py
python3 -B Examples/OfflineStorage/Delivery/replay.py --show "$trial"
python3 -B Examples/OfflineStorage/Delivery/replay.py "$trial"
```

## Prepare the evidence

1. Capture one unbroken monitor log per boot in order as `01.txt`, `02.txt` and so on. Start each file at the `ROOM boot=` line, then keep every conversion, `STORE`, `SEND` and `RETRY` row. Preserve the clock confirmation, HTTP startup, source selection and link changes. Replace address rows with `WIFI lease` in place. Use [the exporter](export.py) to do this and keep all private inputs outside the export. End the final capture just after draining, before the next sample. Never discard an unfinished offer to make a trial pass.
2. In `server.txt` preserve every [receiver](../../RoomMonitor/Archive/serve.py) effect row for the selected boots and interval in log order. Include old boot IDs uploaded after a restart. Use the `ARCHIVE boot=… seq=… effect=…` rows, including repeats and injected refusals. The injected `--busy-start` mode logs each refusal. An ordinary SQLite lock lacks that event and cannot establish the same evidence here.
3. Export [the SQLite receiver](../../RoomMonitor/Archive/README.md#account-for-one-boot) after delivery. Write `readings.csv` with the header `boot,sequence,time_ms,ppm,temp_mc,rh_milli`. Keep all matching identities for the interval. The receiver's boot token is a 16-digit lowercase hex string. Keep its leading zeros. Use acquisition time from the payload.
4. Compare the `--show` output with the independent logs, expected firmware ELF and actual recovery scenario. Save the inspected JSON as `expected.json` for future comparisons. Normal replay checks the observations and a digest covering input names, lengths and bytes. This catches a changed input even when it has the same summary.

## How to read the result

- Each boot starts with the exact pending depth left at the end of the previous capture. Each conversion must have a corresponding local save. The tasks can log the save and the reading in either order. Releases must follow a matching ACK for the oldest outstanding reading in that boot. A reset after ACK but before release requires another confirmation.
- The receiver must report one insertion per identity and any subsequent matching repeats. The export must contain exactly one row per conversion with the original time and all three sensor values. A timeout can leave either a committed row or no request at the receiver.
- `sends` counts completed attempts on USB. `retries` counts those beyond the first logged result for each identity. A reboot can interrupt an in-flight PUT before its result prints. At each such boundary the checker allows one extra receiver observation for the pending head. `needs_interrupted_send` lists identities whose receiver events require that allowance. A reset can interrupt a request only if the head was eligible for upload, including a known route and an online window. An offline-only head cannot explain an extra server event. The logs alone cannot identify the exact interrupted instruction.
- `recovered` is the number pending at startup. `released` counts removals during that boot, including older readings. `longest_interval_ms` measures gaps between successive conversions within that boot. Uptime restarts at zero, so these logs cannot measure wall time spent powered off.

[The tests](test_replay.py) simulate two boots, a missing reply, an interrupted send, an interrupted release, an HTTP refusal and altered evidence. A passing replay covers the recorded conversions only. It cannot prove that a sensor continued measuring through power loss or that unobserved bytes survived an interrupted flash write.

## Run the durable build

Use the [three-board Room Monitor setup](../../RoomMonitor/README.md#prepare-the-boards) on an isolated test network. Use a dedicated 4 MB sensor C6. Its [partition layout](../Comparison/partitions.csv) keeps the settings in place and assigns `outbox` the 256 KiB starting at 0x320000. Start with an erased region or a drained ring. The earlier app did not reserve those bytes. A wrong format or damaged partition is an error. [Capture and inspect a copy](../Snapshot/README.md) before considering an erase.

1. Set up [the Pi receiver](../../RoomMonitor/Archive/README.md#bring-up-the-private-pi-receiver). Keep the same CA, name and logical database for redelivery. Start one receiver at a time. The flags below apply to a fresh process.
2. With the SDK active, build the [trace panel and S3 console](../../RoomMonitor/README.md#prepare-the-boards) and the monitor. Select the actual public test CA.

```sh
./Examples/AirDisplay/build.sh panel-trace
./Examples/RoomMonitor/Central/build.sh
./Examples/RoomMonitor/build.sh "$CA_FILE" durable
python3 -B Examples/RoomMonitor/images.py "$CA_FILE" --monitor durable --panel-trace
python3 -B Examples/RoomMonitor/frames.py --durable
```

3. [Flash only the verified boards](../../Bench/README.md#know-which-board-will-change). For the monitor choose `Examples/RoomMonitor/.build/esp32c6-durable` with the same `--ca`. Use the [continuous room capture](../../RoomMonitor/README.md#capture-a-complete-boot) with that same build path, selected profile, private join line and the options for the trial. Start at empty depth. The runner resets the C6 and provisions clock, network and receiver. A threshold restored from an earlier trial can change the initial revision and subsequent edit results.
4. After the last release, save the receiver log and a consistent SQLite backup. The [exporter](export.py) accepts the filtered room capture, replaces the address with `WIFI lease`, checks the records and writes only the captured boots. It excludes later arrivals on the final boot because the sensor stays powered. Give it a standalone SQLite backup made with the SQLite backup API, with no pending WAL.

```sh
python3 -B Examples/OfflineStorage/Delivery/export.py "$capture" "$server_log" "$backup" "$trial"
python3 -B Examples/OfflineStorage/Delivery/replay.py --show "$trial"
```

## What the worker guarantees

The [sampler](../../RoomMonitor/main/main.cpp) offers a copy with no wait. The [durable worker](../../RoomMonitor/main/durable.cpp) uses a five-event inbox shared by arrivals and receipts. A separate uploader holds one copied head. Only the storage owner touches the ring. Admission can fail when the inbox is full. A later full ring reports `STORE rejected` and drops the newest arrival. Neither case blocks the live view. A storage error stops further admission until restart and inspection.

The service name and public CA file determine a 64-bit destination tag. The selected IPv4 address is a route. A tag mismatch at the head stops delivery. Drain before changing the CA or migrating records. The tag helps detect accidental misrouting. It cannot authenticate the recorder or distinguish two databases sharing that service identity. Keep the receiver's TLS checks and use a dedicated identity for each logical recorder.

On transport errors and 503 responses the worker keeps the same head and backs off from 500 ms to 15 s. It waits for connectivity before opening another request. Setup failures, certificate rejections, other HTTP refusals and malformed receipts slow the worker to one attempt about a minute after each failure. An observed disconnect or a changed receiver address can end that wait sooner. The worker logs `RETRY` with the original identity and elapsed microseconds after a complete wait. It still requires a valid receipt on the current connection. A persistent conflict blocks later history, so repair the receiver before the ring fills.

The dashboard counters have a different meaning from the ordinary build. `queued` includes restored work, live offers and unconfirmed sends. `sent` increments on local release, including records acquired before the current boot. `failed` counts unsuccessful attempts and storage faults. The same reading can contribute to both `failed` and `sent`. Use the original boot and sequence to reconcile, never the counter sum.

[Exercise the clock and receiver repair paths](../Repair/README.md) on two boots. The [timing study](../Rotation/README.md) compares BLE and HTTP callers around sector changes.

## Diagnose a stopped recorder

On the updated monitor, open **Device details** or read `outbox` in the HTTP or WebSocket snapshot. The archived six trials predate these fields. The [worker tests](../../RoomMonitor/DurableTest/README.md) observe these states while operations are still in progress.

| State | Meaning and response |
| --- | --- |
| `volatile` | The ordinary profile keeps only the RAM queue. The three durable rejection counters are unused. |
| `ready` | Storage is running and the sender has no current hold. Check progress in `sent`. This state can include a request in progress. |
| `no_source`, `offline` | A pending head needs a destination or a usable connection. Check provisioning. |
| `transport`, `busy`, `retired` | The sender saw a network failure, a 503 or a changed connection. It retries the same head. |
| `setup`, `certificate`, `refused`, `bad_reply` | Check configuration, time, receiver identity, conflicting values or receipt format. Correct the cause and watch the next one-minute probe. Sending the same `SOURCE` again leaves the selection unchanged. Older images wait indefinitely for a different route or a reconnect. |
| `storage`, `destination`, `unavailable` | The owner stopped, the oldest record belongs to another recorder, or startup could not allocate resources. Preserve the partition, inspect the serial log and [read a copy offline](../Snapshot/README.md). A network reply cannot clear the fault. |

For the durable profile, `dropped` totals three counters. `inbox_full` counts offers the five-entry RAM inbox refused. `flash_full` counts accepted offers the ring later refused. `unavailable` counts offers while storage was stopped. A failed or ambiguous flash commit needs inspection, even with a zero drop count. The counters are per boot. `queued` can include recovered records and work left uncertain when the owner stopped. Read these as separate observations across tasks, never as a transaction. The settings error field refers to the warning limit, not the outbox.
