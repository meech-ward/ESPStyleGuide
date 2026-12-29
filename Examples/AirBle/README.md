# A BLE subscriber that can start before its sensor

[Connection tests](../Connections.md) · [C6 publisher](main/peripheral.cpp) · [Sense subscriber](main/central.cpp) · [Shared snapshot](../AirStation/snapshot.hpp)

The XIAO ESP32-C6 periodically reads an SCD40. An 8 MB XIAO ESP32-S3 Sense subscribes to its latest reading. This is the same job as [the round HTTP display](../AirDisplay/README.md). A returning subscriber wants the current value even if several updates went by. A [history recorder](../Control/Wifi/Flow/README.md) has a different contract.

## Try the saved runs

From the workspace root run `./Examples/AirBle/check.sh`. It exercises both formats on the host and replays both USB streams. Each timestamp is milliseconds since the Linux bench started that capture. P means publisher, C means central, and > marks a command from the bench. Boot IDs and advertising names are temporary test values.

| Run | Observations |
| --- | --- |
| [First subscription run](results/pair1.txt) | 13 connections, 13 subscriptions and 13 reads. STOPPED arrived while the publisher still reported connected. The old test's PASS ended too soon to establish both sides were idle. |
| [First reset](results/restart1.txt) | The initial status confirmed that the previous disconnect eventually completed. A new connection delivered 11. Resetting the C6 interrupted its four-reading batch. The Sense retained 11 as OFFLINE, then cleared it on the next empty read. |
| [Repeated subscription run](results/pair2.txt) | Same delivery counts. The revised check observed the C6 still connected 6 ms after STOPPED. A subsequent status check at 61 ms confirmed both ends idle. These are host observation times. |
| [Repeated reset](results/restart2.txt) | Same Sense process. After the publisher rebooted, the old identity disappeared and sequences 1 and 2 arrived under a new boot ID. The test also cancelled a scan before connecting. |

Each subscription run starts the Sense first, waits for a failed scan and starts the publisher. A second WATCH and an overlapping SAMPLE are rejected. An orderly disconnect after reading 1 recovers the same reading with an older age. During a longer pause, the C6 samples 3 and 4 without sending notifications. The first read after reconnect returns 4. The subscriber skips 3 by design.

Both runs received eight of eight locally submitted notifications. At age 12,001 ms, reading 8 became STALE. The subscriber stopped and started again. Eight further disconnects did not revive the value. The final two notifications restored LIVE. Across **18 requested drops**, the USB host observed 660–810 ms from issuing DROP to seeing the next current-value read, median 660 ms. This includes scheduling, rediscovery and USB logging. It excludes abrupt resets and periods with advertising paused.

The [replay](replay.py) follows each scan, refusal, disconnect, retry, offline indication and stop in order. It checks the session counters against the peer. These expectations belong to the four recordings above, including their original image digests. The [damage tests](test_replay.py) reject deletion or duplication of each of the 683 lines. They also remove all 102 scan, retry, offline and refusal records across the four files, the gap identified in [review 09](../../Research/Trials.md#sensor-recovery).

## STOP while connecting on the Sense

The [15-cycle recording](results/link-stop.txt) starts just after the [second sensor recovery run](../Control/Wifi/Recovery/Run2/sense.txt). The [C6 sender](../Control/Wifi/Recovery/Run2/sender.txt) was advertising again, retaining its last SCD40 value with no new samples scheduled. It ran the combined `coexist-faults` build. Only the subscriber's USB port was observed during this test.

1. WATCH starts a scan. Poll HELLO until the worker reports `phase=link`. Send STOP immediately. Count the trial only if STOPPED reaches idle on that attempt without the worker accepting a new connection.
2. WATCH again without a delay. Require a new connection, subscription and GATT read from the same attempt. A read proves the single connection slot was usable again. A STOPPED line alone cannot show that.
3. STOP the working subscription. Confirm the worker returns to idle and repeat.

**All 15 trials met both conditions in 9.800 s.** The worker accepted 15 new links, completed 15 new subscriptions and read 15 times. Each read returned STALE for the same old sample, sequence 5 at 1,048 ppm. Its reported age advanced from 43,123 to 52,243 ms. The 5,120-byte worker stack reported 3,472 bytes free throughout. The counters ended at 31 attempts, 16 links, 16 subscriptions, 17 reads, 7 notifications and zero queue drops, including the previous run.

| USB host observation | Min | Median | Max |
| --- | ---: | ---: | ---: |
| STOP after `phase=link` to STOPPED | 3 ms | 5 ms | 6 ms |
| Next WATCH to GATT read | 459 ms | 533 ms | 741 ms |

HELLO polling and USB scheduling affect these intervals. The controller can still complete a link while STOP is in flight. The recording cannot distinguish cancellation inside the controller from a late link closed by the worker. The [host test](CentralTest/check.cpp) forces both event orders.

To repeat, leave the sender advertising after [the recovery procedure](../Control/Wifi/Recovery/README.md). Wait for the last reading to expire, stop the Sense watch and close its console. Keep the Sense ELF used for flashing under `Examples/AirBle/.build/esp32s3`. From the workspace root run the [single-port test](stop_trial.py) with the same bench variables as below.

```sh
python3 -B Examples/AirBle/stop_trial.py --host "$USB_HOST" --sense "$SENSE_ID" > /tmp/air-ble-stop.txt
```

The runner verifies the Sense digest, uses selector `a17c0001` by default and allows up to three tries per requested hit within a 60-second USB session. The [archived replay](replay_stop.py) checks all 15 exact trial paths and their timing summaries. The [tests](test_replay.py) also feed the captured replies to the live runner and reject every single-line omission or duplication across all 471 lines. A separate SHA-256 check covers the original bytes of all five recordings. A fresh capture can have different timings and payloads.

## What a returning subscriber needs

The Sense copies borrowed callback data into a bounded queue. One worker owns discovery, subscription and retry. An attempt number fences late callbacks. Each new connection needs discovery of the service, characteristic and descriptor, followed by a subscription and a read. A link can fail between any two of those steps. The last good reading stays visibly offline while the worker retries with delays from 250 ms to 4 s.

| Event | Decision in the [worker](main/central.cpp) |
| --- | --- |
| STOP while connecting | A successful connect request owns the only slot until its terminal event. A cancellation request may lose the race. If the link arrives, close it before reporting STOPPED. A later attempt may reuse the numeric handle. |
| Advertisement burst | Request duplicate filtering and leave four queue slots for control traffic. Count discarded advertisements and keep scanning. |
| Missed notification in the local queue | Read the current value after the queue drains enough to process the request. Allow at most one outstanding GATT request and space pressure-triggered reads by at least one second. |
| Lost control event | Close and retry. A dropped link event records the attempt separately so cleanup can find a completed connection by peer address. |
| First transition to STALE | Show STALE, then read once. Reading the same value cannot reduce its age. |
| No traffic while WAITING, STALE or SENSOR | Request another read after 30 s of silence. A final reading or fault may still be available even when the notification was lost. |
| A notification overtakes a read | Ignore an older response. A response about the same reading cannot clear the fault delivered by the intervening notification. |
| NimBLE reset | Wait for synchronization and infer the local address again before scanning. |

An accepted connect can briefly be absent from both NimBLE's pending-operation query and its connection lookup. The [ESP-IDF 6.1.1 implementation](https://github.com/espressif/esp-idf/blob/v6.1.1/components/bt/host/nimble/nimble/nimble/host/src/ble_gap.c#L4154-L4250) clears the pending state before inserting the link. The worker keeps ownership across that gap. If the host neither completes the request nor resets, the worker remains in `closing` and rejects another WATCH. Check HELLO on both ends when diagnosing a stall.

Run `SANITIZE=1 ./Examples/AirBle/check.sh` from the workspace root to include address and undefined-behavior sanitizers in the [central simulation](CentralTest/check.cpp). The test links the production worker, supplies a finite FreeRTOS queue, drives its callbacks and advances a test clock. It exercises STOP during that lookup gap, cancellation winning, a late callback with a reused handle, queue saturation, a drop between subscription and the first read, host reset and a missed first and last update. It checks behavior for these event orders. The frequency of these races on live links, scheduler timing and power still need device measurements.

## Build and run on the bench

1. Follow [the SCD40 wiring checks](../AirStation/README.md#bench-setup). Only the C6 and the 8 MB Sense participate. The camera and microphone stay idle. The BLE service is unauthenticated. A matching advertising name selects a test peer and proves no identity.
2. Run `./check.sh air-ble`. It builds the two targets sequentially. For one build use `./check.sh air-ble sensor` or `./check.sh air-ble sense`. Separate build and lock files share IDF's managed component directory. During a concurrent build the Sense configuration removed the C6's optional sensor driver. The pair command avoids that race.
3. Use [the bench tool](../Bench/README.md#know-which-board-will-change) with the confirmed C6 and Sense selectors. Flash `Examples/AirBle/.build/esp32c6` to the 4 MB sensor board and `Examples/AirBle/.build/esp32s3` to the 8 MB Sense. Close other monitors. Start with both boards freshly booted. The first test expects sequence one.
4. Set the three local shell variables below. The [test runner](trial.py) uses the same SSH account, pyserial environment and per-board locks as the bench. The second command resets the selected C6 via the bench flash-size probe while the Sense remains connected.

```sh
python3 -B Examples/AirBle/trial.py --host "$USB_HOST" --sensor "$C6_ID" --sense "$SENSE_ID"
python3 -B Examples/AirBle/trial.py --host "$USB_HOST" --sensor "$C6_ID" --sense "$SENSE_ID" --restart
```

For a manual session use `WATCH 0123abcd` on the Sense, `START 0123abcd` on the C6, then `SAMPLE 8` on the C6 after subscription. Pick eight lowercase hex digits for this pair. Send `DROP` to disconnect once. Use `PAUSE` and a later `START` to keep advertising off through multiple samples. `HELLO` reports status on either end. `STOP` on the Sense ends its watch. `PAUSE` leaves a running measurement batch alone. Check both peers before changing roles.

## Ownership and cost

The C6 sampler owns the I²C driver. The same [batch function](../Control/Wifi/main/sample.cpp) serves the BLE-only publisher, the Wi-Fi sensor and the [combined profile](../Control/Wifi/Coexist/README.md). The following ownership details describe BLE-only operation. The sampler and console post values to a four-entry queue. They can wait if the host falls behind. The NimBLE host owns the current reading and subscription. A successful notification call reports local submission. Only the receiving side can show what it actually observed.

Choose the publisher by the cost of a delay. Both variants retain the latest state for GATT reads.

| Publisher | If NimBLE rejects a notification |
| --- | --- |
| [BLE-only](main/peripheral.cpp) | One attempt per update. Count the failure and keep the value readable. The Sense can recover it when the previous reading goes stale or after 30 seconds of silence. A newer value can replace it first. |
| [Combined Wi-Fi and BLE](../Control/Wifi/main/ble_latest.cpp) | Schedule up to three more submissions after delays of 50, 100 and 200 ms. Recompute age and allocate a new buffer on each try. A newer update supersedes the retry. Unsubscribe, disconnect or a host reset clears pending retries. |

The [three-board recovery experiment](../Control/Wifi/Recovery/README.md) injected two local submission failures on the combined sender. The [Sense](../Control/Wifi/Recovery/Run2/sense.txt) still received reading 2 and the first fault for that reading. The BLE-only publisher has no equivalent device fault injection. It also lacks the combined publisher's NimBLE reset handling. For a history of every measurement, use the recorder linked above.

The [20-byte format](main/wire.hpp) carries a 32-bit boot nonce, sequence, CO₂, offset temperature, humidity, age and error. The all-zero measurement prefix means empty. Age saturates at 65,535 ms on the wire, above the 12-second stale threshold. An old sample first observed after that limit has a lower bound on its age. The boot nonce is suitable for this short bench run. Durable records use a separate identity scheme. The [host checks](check.cpp) exercise signed values, boundaries, empty and corrupt frames, repeated readings and both transport adapters.

ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, GNU C23, `-Os`, exceptions and RTTI off. The four original recordings used 591,312 bytes of publisher flash and 413,056 bytes of subscriber flash. Both subscription runs reported zero queue drops. The 5,120-byte worker stack had at least 3,584 bytes left in the reports. The C6 sampler had at least 5,112 of 6,144 bytes left.

The revised Sense image measured 413,968 bytes (+912), including the [build path mapping](main/CMakeLists.txt) and the shared snapshot change. The compiled S3 types show a 160-byte owner (previously 144) plus four new 4-byte atomics. Queue payload remains 12 × 64 = 768 bytes before FreeRTOS bookkeeping. The new subscriber can perform additional reads after the original subscription read. Remeasure stack and traffic for the intended workload.

## Reproduce the two images

On 14 December 2026 a second, clean copy of the build inputs produced identical application binaries and ELF files with the same SDK and compiler. Neither application contained its checkout prefix. The [CMake option](main/CMakeLists.txt) covers the common startup and sampler sources outside the project directory. The four earlier USB recordings keep their original digests.

| Profile | Application bytes | ELF SHA-256 |
| --- | ---: | --- |
| C6 publisher | 591,280 | `803632718f24408fdefe125d42e887180e7fcf8d7c2cb9a8b4de11803db29c09` |
| Sense subscriber | 413,968 | `079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f` |

For a fresh comparison, build the same sources with `./check.sh air-ble` in two different directories. Set `OTHER` to the second workspace root. From the first root, compare each application file directly.

```sh
for target in esp32c6 esp32s3; do
    app="Examples/AirBle/.build/$target/air_ble"
    shasum -a 256 "$app.elf" "$OTHER/$app.elf"
    cmp "$app.elf" "$OTHER/$app.elf" || exit 1
    cmp "$app.bin" "$OTHER/$app.bin" || exit 1
done
```
