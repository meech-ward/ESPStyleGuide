# Keep a camera preview responsive under load

[Examples](../README.md) · [Combine features](../Composition/README.md) · [Camera and audio separately](../SenseStream/README.md)

A classroom monitor has two people watching the camera. One laptop stops reading. Can the other still see fresh frames? Can the teacher still check the sensor?

On the XIAO ESP32-S3 Sense, **two viewers shared one 65,544-byte send buffer**. One HTTPD task finishes the first reply before starting another. The separate camera task keeps capturing, so it owns a different snapshot. With a 50 ms send budget the worst healthy request during nine induced stalls was 98 ms across the three comparison runs. Treat that number as a measurement on this link. A slower network may need a larger budget.

## Follow a request

1. [Startup](main/main.cpp) initializes the shared station, then starts the BLE subscriber, camera, preview server and status server. This example waits for its first Wi-Fi lease. Each optional feature reports its own startup result. Basic networking and the status server are required. These services live until reset.
2. [The producer](main/camera.cpp) selects OV2640 color bars, checks the register directly and drains four warmup frames. It checks the register and JPEG boundaries again on every capture. A `unique_ptr` returns each driver frame. A mutex protects a single 64 KiB PSRAM snapshot. An invalid capture clears the snapshot and stops the producer. Test frames only. The microphone stays off.
3. A [viewer](viewer.py) sends `NEXT` on `/preview`, port 8131. [The server](main/preview.cpp) takes a lease, copies the current snapshot and releases the camera lock before sending. The binary reply begins with two network-order unsigned 32-bit values, the frame sequence and age in milliseconds at copy time. A baseline 320 × 240 JPEG follows. The client validates the header and boundaries, then discards the data. It never measures when an image appeared on screen.
4. [Viewers](main/viewers.hpp) returns `std::expected<std::span<std::uint8_t>, Refusal>`. The span lasts for one synchronous reply. Its bytes can be overwritten by the very next request. Returning `BUSY` and `NO_MEMORY` separately gives callers different recovery choices. A [camera copy](main/camera.hpp) uses `std::optional` because every missing or stale frame has the same immediate outcome, `WAIT`. Check `/status` before deciding whether to keep polling.
5. [The BLE worker](../AirBle/main/central.cpp) subscribes to the [SCD40 publisher](../Control/Wifi/Coexist/README.md) and reads after subscribing. [The adapter](main/subscriber.cpp) exposes counters and the last sequence. An HTTP observation of a sequence can follow a read or a notification. `sample` alone cannot tell the reader whether the value is live. Use the [original status model](../AirBle/README.md) for a user-facing freshness decision.

**What to drop first.** Keep only the latest camera snapshot. Give an idle connection five seconds since open or its last valid request, with a best-effort sweep every 250 ms on the server task. Refuse the third viewer while two have leases. A spare socket lets it receive `BUSY` and try again after a lease frees up. Once all three preview sockets are occupied the next handshake can time out. Keep client deadlines. If a send is incomplete, close that stream so the next JPEG cannot be mistaken for the tail of the previous one.

**What to keep separate.** HTTP status uses its own task and port, with three sockets and a 6,144-byte configured task stack. Both servers still share the device, network stack and radio. This separation protects against occupied preview sockets. It gives no guarantee during radio loss, global heap exhaustion or saturation of the status service itself. If you switch to asynchronous sends, workers in parallel or DMA, keep each buffer alive until that user finishes.

## Run the example

Use a dedicated, isolated bench. The service has no authentication or TLS. `POST /fail` intentionally affects the next scratch allocation. Leave it out of a deployed app. Follow the [review milestone](../../Research/README.md#dedicated-security-review) before introducing private media, accounts or external access.

```sh
./Examples/Preview/host.sh
SANITIZE=1 ./Examples/Preview/host.sh
./check.sh preview
./check.sh wifi coexist
```

The first two run entirely offline. The [camera tests](CameraTest/check.cpp) drive the producer through setup failures, readback loss, driver reuse, the 500,000 and 500,001 µs boundary and cleanup. The [subscriber checks](SubscriberTest/check.sh) exercise startup, late sync, re-subscription and admission into a full 12-event queue. [Lease tests](slots.cpp) use release settings with assertions disabled. [Viewer tests](test_viewer.py) split messages across reads. [Replay checks](replay.py) compare the metadata to the workload, and [negative tests](test_replay.py) change the saved observations.

Use the [USB bench](../Bench/README.md) to match the 8 MB Sense to `Examples/Preview/.build/esp32s3`, and the 4 MB sensor C6 to `Examples/Control/Wifi/.build/esp32c6-coexist`. Flash their complete profiles and provision privately over USB. No SD card is required. The receiver must reach both boards. A single network is sufficient with a good link.

On this assembly the direct IoT link at −80 dBm joined after the USB `LOWPOWER` command but the second pull in a short trial timed out. For the recorded tests the sensor stayed on that network. A separate C6 with its round display left idle ran [LocalLink](../LocalLink/README.md). The Sense and the Pi's spare Wi-Fi interface joined that temporary network. The primary network and management route stayed in place. The Sense used the same diagnostic cap on this link. No claim about the cause of the radio problem follows from these trials.

Run from `Examples/Preview` on the receiving machine, or copy `trial.py`, `viewer.py`, `replay.py`, `reconnect.py` and [exercise.py](../Control/Wifi/exercise.py) together. Use Python 3.10 or later. Keep the same receiver database across trials on a sender boot. Close other controllers first.

```sh
python3 -Bu trial.py "$SENSE" "$SENDER" --db readings.db > run.jsonl
python3 -B replay.py run.jsonl
```

[The trial](trial.py) requests a ten-reading batch on the C6. It commits each reading to SQLite before acknowledging it. It compares the recorded IDs against status from the BLE subscriber on the Sense. The initial read can still be pending once subscription succeeds. If the recorder is interrupted, follow the [resumption procedure](../Control/Wifi/README.md) before starting another batch. The sender must have no outstanding readings.

| Call on port 8130 | What the caller learns |
| --- | --- |
| `GET /status` | Startup errors, counters, latest sequence, free memory and stack watermarks. Each subsystem supplies its own snapshot. |
| `POST /watch?0123abcd` | Replace the example tag with the last eight lowercase hex digits from the publisher's `INFO` boot field. Observe `subs` and `sample` afterward. |
| `POST /stop` | Stop watching. The USB station, camera and servers keep running. |
| `POST /fail` | Arm a one-shot allocation larger than all available PSRAM. With a live viewer this remains armed until the final close and next first viewer. Repeated arms coalesce. |

For BLE commands `REQUESTED` means accepted into the queue. Invalid selectors return 400. A full queue or unavailable subscriber returns 503. These branches have host coverage at the queue boundary. The device trials use ordinary commands. An allocator rejection here exercises a real null return with heap abort disabled. It does not simulate system-wide memory exhaustion or establish that every SDK startup function can recover from it.


## What happened on 15 December 2026

The Pi pulled a frame at most eight times per second on the primary connection, with one request outstanding. It also issued individual HTTP status requests. It added a second reader at roughly 2.5 requests per second, filled the spare connection, tried a fourth handshake with a one-second timeout, then released one viewer. The third viewer reused its connection. The trial also left a viewer idle, sent ten credits without reading on a small receive buffer three times and cycled another viewer through 16 opens and closes. JPEG sequences can skip or repeat because this is a preview.

Each comparison ran three times on one boot per image, in the order shown. The last row repeats the workload on the shipped example after changing BLE command admission. Times use the receiver's monotonic clock and nearest-rank p95. The stall column covers primary requests completed during the three slow-reader intervals per trial. HTTP covers all status GETs. The memory column is the median free PSRAM with one active viewer minus the median with two, calculated separately for each run. A negative eight bytes is measurement variation.

| Image | Second viewer PSRAM delta, B | Healthy requests during stalls | Stall p95 / max, ms | HTTP p95 / max, ms | Max reply on device, ms | Minimum free internal, B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Separate buffers, 150 ms | 67,580 / 67,580 / 67,580 | 127 | 99 / 187 | 99 / 168 | 165.389 | 40,532 |
| Shared, 150 ms | −8 / 0 / 0 | 126 | 86 / 182 | 99 / 164 | 162.736 | 40,452 |
| Shared, 50 ms | −8 / 0 / −8 | 120 | 78 / 98 | 99 / 177 | 60.973 | 40,716 |
| Current, 50 ms | −8 | 40 | 74 / 86 | 96 / 173 | 58.201 | 40,752 |

![Healthy viewer latency for each of the six shared-buffer trials](results/latency.svg)

- Across the ten runs the Pi validated **4,168 JPEG replies**, completed **2,119 status GETs** and stored **100 SCD40 readings**. Each sequence from 3 through 102 also appeared in the Sense's status. The four images ran against the same C6 boot. Each trial observed one new BLE subscription, three slow-reader send failures, one idle expiry, two `BUSY` replies, one `NO_MEMORY` and a fourth handshake timeout. None required a device reset. The test samples the latest BLE state. It makes no claim that every notification is delivered exactly once.
- The one-buffer design saves a 65,544-byte application allocation while two viewers are active. The measured heap difference also includes allocator and networking effects. In the separate design, the second viewer hit the failed allocation. In the shared design it joined successfully, and the failure remained armed through the churn. Once the last viewer left, the first new request got `NO_MEMORY`. That viewer's next request succeeded on the same socket. These different retry steps change total frame counts and duration with a primary viewer. Compare timings within the same phase.
- The [send loop](main/preview.cpp) gives each HTTPD send call its own budget. The WebSocket header and payload can be separate calls. Task scheduling and a tick of sleep can extend elapsed time. The largest measured whole reply on the 50 ms comparison image was 60.973 ms. A successful send means the local stack accepted bytes. Receiver timing includes network and scheduling delays.
- The minimum observed largest internal block was **31,744 B** across all four images. The current image had at least 4,900 B left on the camera task, 3,548 B on the BLE worker, 3,932 B on preview and 3,024 B on status at the sampled watermarks. Its longest observed driver hold was 9,435 µs, measured from return of the driver call through the return of the buffer. The maximum reported JPEG age at copy was 64 ms. These short runs cover neither fragmentation over days nor an arbitrary number of clients.

**Decision for this app.** Share the send buffer and use the shorter budget on the short-range test link. Preserve the separate status path and require a retry after a failed send. Re-run on the intended network, image size and frame rate. These measurements used approximately 5.4 KB color-bar JPEGs. Larger scene frames, encryption, audio or overlapping writes change the problem.

### Disconnect the station during capture

On the current build, after the normal trial, start [reconnect.py](reconnect.py). Send one `DROP` command over the Sense's USB console a few seconds after the `ready` row. Leave the sender and AP running. This test assumes the Sense gets its address back. A deployment with changing addresses also needs a way to find the new one.

```sh
python3 -Bu reconnect.py "$SENSE" "$SENDER" --db readings.db > reconnect.jsonl
python3 -B reconnect.py --replay reconnect.jsonl
```

The [USB log](results/drop.txt) recorded the requested disconnect at −60 dBm. The SSH session carrying serial output ended before the new lease was logged. The [receiver](results/reconnect.jsonl) recorded two timeouts followed by a fresh WebSocket handshake to the original address. **2,868 ms** separated the last good frame and the next one. The sequence advanced by 70 and the new JPEG was 40 ms old at copy. This interval includes the client timeout and retry delays. The Sense boot ID stayed the same and the subscription count did not increase again. All five SCD40 sequences, 103 through 107, reached SQLite and appeared in the BLE status observations. The control path remained dependent on Wi-Fi. A final read-only check of the receiver database counted 105 rows across 11 batches on one sender boot, with no gaps, sensor errors or queue drops. The temporary database was then removed.

### Reproduce the comparison

Run [`./Examples/Preview/reproduce.sh`](reproduce.sh) to check all four images in a disposable source tree. It compares application bytes and ELF hashes with the [image manifest](results/images.json). The [result checksums](results/sha256.txt) cover the captured metadata and three comparison patches. The traces contain relative times, counters and a random boot tag. They do not contain network credentials, device addresses, JPEG payloads or room measurements. Run `python3 -B Examples/Preview/replay.py` from the root to verify the archive and print the table inputs. Timing and heap values are observations. The replay requires the recorded workload and checks causal events including recovery, sequence order and slot release. It does not require new runs to reproduce the exact milliseconds.

Use a scratch copy of the workspace with the same SDK. Apply patches cumulatively in the listed order to reproduce the earlier sources. Run `./check.sh preview` from the root after each step and flash only the matching Sense build. Each S3 profile used ESP-IDF 6.1.1, GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off, 8 MB DIO at 40 MHz, octal PSRAM at 80 MHz and esp32-camera 2.2.0.

| Image | Additional step | App bytes | ELF SHA-256 |
| --- | --- | ---: | --- |
| Current | Unchanged source | 1,075,472 | `a99b3e96335b66771e2cf6142ca67a2eb41289e6ef4aa2f21fe57c3e759837f3` |
| Shared, 50 ms | `patch -p1 < Examples/Preview/results/commands.patch` | 1,075,440 | `9d2967e63a341b2970759c068925406fc0d9420814f09262044fc010863c447f` |
| Shared, 150 ms | `(cd Examples/Preview && patch -p1 < results/budget.patch)` | 1,075,440 | `1e50653000ade5d7fa7e278fe27d85e935cc01027f97f8d833d12628c547a23f` |
| Separate buffers, 150 ms | `(cd Examples/Preview && patch -p1 < results/per-viewer.patch)` | 1,075,392 | `8bfafe69248f3ae912887ad90199c38955d2933a1d9cec45b22616a1ac836997` |

For the separate-buffer image pass `--per-viewer` to both `trial.py` and `replay.py run.jsonl`. The C6 coexist sender used ELF `63f60712923a7493947abdba832f1a15cd3b59cce6c23b53858727595c174e2c`. The C6 local AP used `a514d71d9ceaf561d0623f22d914aa60e7c934beb72dbc72d3349f04dbb16de5`.

The [station selector](../components/bench_wifi/selection.hpp) still uses atomic operations on tasks. The S3 PSRAM toolchain rejects a compile-time requirement that those operations always be lock-free. See the [SenseStream measurements](../SenseStream/README.md) before choosing a callback synchronization method. Private rebuilds of SenseStream Wi-Fi and the AirBle subscriber increased the respective application sizes by 208 B and 64 B compared with the earlier local images, with unchanged static RAM. Existing archived runs for those examples describe their original firmware.
