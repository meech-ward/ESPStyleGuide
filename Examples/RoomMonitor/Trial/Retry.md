# When should the uploader try again?

**Keep the ordinary one-retry policy for this example.** Skipping retries under load let the Pi store five more readings when its replies arrived late. The same change cost four readings when the Pi declined the first request. The queue can tell you that someone is waiting. It cannot tell you whether the last write committed.

[Replay all fourteen runs](README.md) · [Worker](../main/archive.cpp) · [Test receiver](../Archive/serve.py) · [Original measurements](Bench.md) · [Review questions](../../../Research/Trials.md#receipt-time)

## Change one decision

The [monitor](../README.md) offers each conversion to a four-slot queue with zero wait. One additional job can be active. A job keeps its boot, sequence, value, destination and connection generation. A matching receipt confirms the write. The ordinary worker permits one retry after a transport or busy result while the destination is still current.

Both diagnostic workers measured the number of **other jobs waiting** when the first attempt finished. `retry-always` kept the ordinary policy. `retry-empty` allowed the retry only when the count was zero. Both used the same nominal 250 ms delay. New work arriving during that delay did not cancel a chosen retry. [The host test](../Archive/check.cpp) forces that ordering.

On 22 December 2026 we ran the [same bench](Bench.md) with the SCD40 C6 uploading to the Pi and the second C6 polling for the round display. Each row is one fresh monitor boot ending at an idle snapshot. The first conversion in each boot preceded destination setup and is counted in readings only. Stored includes confirmed. A queue refusal happens before the worker gets a job.

| Receiver behavior | Retry when eligible | Readings | Retries | Full queue | Stored | Confirmed | Longest queue wait |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Late reply](always-slow/expected.json) | Always | 26 | 10 | 5 | 20 | 10 | 33.505 s |
| [Late reply](empty-slow/expected.json) | Only if empty | 26 | 1 | 0 | 25 | 14 | 3.455 s |
| [First request refused](always-busy/expected.json) | Always | 20 | 11 | 0 | 19 | 19 | 14.694 s |
| [First request refused](empty-busy/expected.json) | Only if empty | 20 | 7 | 0 | 15 | 15 | 3.012 s |

- **Late reply.** Through sequence 12 the Pi slept four seconds after committing, including on identical repeats. Its single server thread also delayed the next TLS connection. The [ordinary decisions](always-slow/monitor.txt) led to ten [duplicate submissions](always-slow/server.txt) without a usable reply. The [conditional worker](empty-slow/monitor.txt) repeated only 2. It admitted all remaining readings. The Pi stored 2–12 without a receipt reaching the device in time.
- **Refusal.** Through 12 the Pi waited 2.2 seconds per request and returned HTTP 503 before storage on each first request. With the ordinary policy [all eleven second attempts committed](always-busy/server.txt). With the conditional policy [4, 6, 8 and 11](empty-busy/server.txt) never got another attempt and were absent from [SQLite](empty-busy/readings.csv). The receiver log establishes what this particular 503 meant.
- **Limits.** These are separate boots with different readings and scheduling. We ran the two workloads in reverse order for the second policy. The comparison shows a failure mode in each direction. It does not estimate how often either will occur in service. A transport failure alone leaves storage unknown. Include a receiver that never saw the request before adopting a policy that skips retries on transport errors.

`wait_us` runs from preparing the offer to the worker starting that job. The [trace](always-slow/monitor.txt) records the first result and duration, waiting count, actual delay, second duration and terminal result. Worker service time excludes the queue wait. In the slow control one job took 9.128 s while the longest conversion interval was 4.901 s.

The [review model](../../../Research/Trials.md#receipt-time) estimated 4.42 s per attempt from older whole-job times. For the ten slow control jobs with a retry, `first_us` averaged 4.424 s, `backoff_us` averaged 0.246 s and `second_us` averaged 4.265 s. The first attempt at reading 2 took 3.551 s and its retry took 4.264 s. Dividing one job in half would hide that difference.

## Disconnect with work outstanding

The [three earlier drops](Bench.md) followed completed jobs. To catch a loaded worker, start the slow receiver and send `DROP` after the **first confirmed receipt**, which came from 14 in both runs. Count queued offers without a logged result at the actual disconnect. The [bench runner](../../Bench/bench.py) can require a nonempty set and checks for a lease and another receipt.

The [original image](backlog/monitor.txt) and [rebuilt default](reload/monitor.txt) both had 16, 18, 19 and 21 outstanding. Each retired those four jobs when their connection generation changed. Both confirmed 22 after a new lease. Only the rebuilt run recorded the failed connection open. Neither log establishes whether any request bytes were in flight at disconnect.

Through reading 26, both [first](backlog/expected.json) and [repeat](reload/expected.json) runs had six confirmed deliveries and ten stored without a matching receipt. The four retired jobs were absent from the database. Five additional readings had been refused by the full queue and one lacked a destination. A job retired after the receiver committed could have a different storage outcome. Always compare both endpoints.

## Hold just the monitor offline

The `outage` image deferred the monitor's reconnect attempt for 35 seconds after a successful USB `DROP`. The Pi, receiver and display stayed online. This isolates station loss. It doesn't measure an access point reboot, weak signal or a failed radio.

1. [Reading 6](outage/monitor.txt) received a receipt. Between the station disconnect and the new lease, conversions 7–13 were all accepted by the queue. The first and last of those samples were 28.320 s apart. The worker logged two failed opens per job, finished each in under 265 ms and had zero other jobs waiting at the first failure. [None of the seven reached SQLite](outage/readings.csv). More queue capacity alone would have changed nothing here.
2. [The S3](outage/console.txt) stayed connected. Five BLE reads during the interruption agreed with the C6 readings in their USB windows. They bracketed two successful edits from 1,000 to 900 ppm and back to 1,000. We checked the revision, persisted setting status, readback and subsequent conversions. GATT carries no conversion sequence. The windows narrow the possible samples. Equal ppm values alone cannot identify a conversion.
3. The C6 callbacks took 4.758 and 4.821 ms through the setting decision. S3 write round trips took 22.453 and 22.554 ms. Both callbacks showed a 4,528-byte free stack low point on the 6,144-byte NimBLE host stack. Two saves do not establish a margin for flash erases or other callbacks.
4. [The panel](outage/panel.txt) marked 6 offline and aged the retained value to 38 s. The first new live view and the first post-lease receipt both named 14. At [the snapshot](outage/expected.json), 10 of 18 conversions were confirmed, seven absent and one made before destination setup.

[The follow-up experiment](../../OfflineStorage/Delivery/README.md) held the station offline for ten minutes. A flash queue retained all 127 readings acquired during the interruption. It also cost an extra task, partition and recovery protocol.

If history matters, design a place to retain unconfirmed work across a link change. Specify how to identify the same receiver, deduplicate repeats, expire old work and handle a full store or reset. A live display and an empty queue can both look healthy after losing history.

## Repeat on the same three boards

Use the [board checks](../README.md#prepare-the-boards), the Pi’s temporary public CA, [dedicated receiver](../Archive/README.md#bring-up-the-private-pi-receiver) and trusted isolated network. Use one receiver process per trial, with its output saved. Keep normal panel polling active with `panel-trace`. Start at a saved 1,000 ppm. Keep ordinary Wi-Fi provisioning and the same intervals in each run.

```sh
# Activate your ESP-IDF environment first.
./Examples/AirDisplay/build.sh panel-trace
./Examples/RoomMonitor/Central/build.sh
./Examples/RoomMonitor/build.sh "$CA_FILE"
for profile in retry-always retry-empty outage
do
    ./Examples/RoomMonitor/build.sh "$CA_FILE" "$profile"
    python3 -B Examples/RoomMonitor/images.py "$CA_FILE" --monitor "$profile" --panel-trace
done
```

Flash only the identified monitor C6 with the selected image. Use the same build directory with [the USB runner](../README.md#capture-a-complete-boot). The diagnostic paths end in `.build/esp32c6-<profile>`. Use `.build/esp32c6` for the default. Reset once at the start of each recording and keep USB open through the snapshot.

| Firmware | Receiver option | Runner options and target |
| --- | --- | --- |
| Default | `--slow-start` | `--drop-after 1 --require-backlog`. Allow 140 s or longer. Check receipt after a new lease and take a snapshot at 26 |
| Each retry profile | `--slow-start` | No drop. Allow 140 s or longer, snapshot at 26 |
| Each retry profile | `--busy-start` | No drop. Allow 110 s or longer, snapshot at 20 |
| `outage` | Ordinary | `--drop-after 5`. Connect and read on BLE before the drop. Allow 110 s or longer, snapshot at 18 |

For the outage, follow the [console sequence](outage/console.txt). Record the monitor's latest USB sequence before and after each command. Read before and after both edits, read again later while offline and after the new lease, then disconnect. Restore the starting limit. The [replay](README.md#replay-a-retry-or-outage-trial) checks these exact captures. A different schedule may move a reading across a command or a disconnect. Inspect the actual sequence boundaries before comparing two runs.

Take the [idle snapshot and database backup](../Archive/README.md#account-for-one-boot) with all corresponding results logged. If the queue hasn't drained, extend the run and report the changed endpoint. Save the Pi effects, monitor, panel and optional S3 console as separate files. Keep raw addresses, Wi-Fi settings, certificate keys and the database private. Restore the ordinary image after the diagnostic runs and clear the receiver address with `SOURCE 0.0.0.0` when finished.

## What did instrumentation cost?

[Image measurements](clients/retry-images.txt) used ESP-IDF 6.1.1 on the same 4 MB C6. The default application remained 1,453,440 bytes with 166,723 bytes static DIRAM and the same [compiler frame sizes](../results/frames.txt). The retry images each added 432 bytes of flash. The outage image added 496 bytes relative to the default. Static DIRAM was unchanged. Tracing also adds an eight-byte timestamp to the copied job, including each of four dynamically allocated queue slots, timing calls and serial output. Keep trace builds separate from a production cost estimate.
