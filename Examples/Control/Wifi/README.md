# One LED, one display reader and one durable receiver

[Combine the sensor, history, BLE, HTTP and verified HTTPS uploads](Upload/README.md) · [Compare observed behavior after a failed sensor read](Recovery/README.md)

The XIAO ESP32-C6 or XIAO ESP32-S3 Plus serves WebSocket commands at `/control` and a read-only HTTP snapshot at `/latest`. A [standard library Python client](exercise.py) drives the [C6 active-low GPIO15 LED](https://files.seeedstudio.com/wiki/SeeedStudio-XIAO-ESP32C6/XIAO_ESP32_C6_v1.0_SCH_260114.pdf#page=5), receives measurements and records them in SQLite. Use a dedicated test network. This plaintext example gives control to the newest WebSocket connection. Leave motors disconnected.

## Reproduce

From the workspace root, run `./Examples/Control/Wifi/check.sh` for the offline parser, recorder and database checks. The [underlying control tests](../Control.cpp) run with `./Examples/Control/check.sh`. Use the [activated SDK](../../../README.md#run-the-checks) for firmware.

```sh
./Examples/Control/Wifi/build.sh
./Examples/Control/Wifi/build.sh sensor
./Examples/Control/Wifi/build.sh coexist
./Examples/Control/Wifi/build.sh coexist-watch
./Examples/Control/Wifi/build.sh coexist-faults
./Examples/Control/Wifi/build.sh coexist-nack
./Examples/Control/Wifi/build.sh plus
./Examples/Control/Wifi/build.sh plus-burst
```

The generated data and real SCD4x builds write to `.build/esp32c6` and `.build/esp32c6-sensor` respectively. Both target the 4 MB C6. The second uses the [AirStation wiring](../../AirStation/README.md#bench-setup). The optional `plus` variant generates data on a bare **16 MB XIAO ESP32-S3 Plus**, writes to `.build/esp32s3` and uses [active-low GPIO21](https://files.seeedstudio.com/wiki/XIAO/Seeed_Studio_XIAO_ESP32-S3_Series_Datasheet-26.11.3.pdf#page=37). The `plus-burst` build selects 16 history slots and writes to `.build/esp32s3-burst`. Leave SD disconnected. Choose one image and flash the identified board separately. Provision over USB with the [bench component](../../components/bench_wifi/bench_wifi.cpp) after each reset. Wait for `CONTROL ready` and check the reported source.

The [coexist profile](Coexist/README.md) adds a BLE publisher to the C6 sensor setup. It writes to `.build/esp32c6-coexist` and uses the larger single-app partition. The `coexist-watch` build in `.build/esp32c6-coexist-watch` uses a fixed public test name, so the same subscriber can rediscover a rebooted station. Flash the partition table with the image. The [fault trial](Recovery/README.md) and [I²C NACK trial](Recovery/Nack.md) each add their own test instrumentation to the fixed-name build. Keep those profiles on the isolated single-sensor bench.

Run these on a host that can reach the board. Substitute the board address for `$IP`. Only `exercise.py` needs to be on that host. Use the generated build for the first two commands.

```sh
python3 exercise.py "$IP"
python3 exercise.py "$IP" --repeat 10
python3 exercise.py "$IP" --probe
python3 exercise.py "$IP" --acquire 6 --db readings.sqlite
```

Use a separate database per board. For `--start`, `--acquire` and `--resume`, omitting `--db` selects a persistent `history-<boot>.sqlite` file. The other modes retain their temporary database default. See [recovery after a failed recording](Recovery.md) for how to resume a partial batch and distinguish queue loss from missing conversions. For the real source, test the bare board once with `--expect-missing` before fitting a confirmed sensor with power off. Each real reading normally takes five seconds. A [second C6](../../AirDisplay/README.md) can display the latest value while the receiver is running.

To isolate network failure, run `--start 60` on the generated build. Send `DROP` over USB while it samples. After rejoin, run `--resume --expected-boot TOKEN` with the boot token from the first command. If the receiver already committed and acknowledged rows before an interruption, pass the same persistent database to `--resume`. A board reset loses pending RAM samples.

## Physical SCD40 and simultaneous display

The [paired test](../../AirStation/History/scd40/README.md) uses the `sensor` profile and [sensor_trial.py](sensor_trial.py) alongside [exercise.py](exercise.py) on the Pi. It closes the first connection after saving a reading but before acknowledging it. On reconnect, the oldest item must match the durable row including the sensor timestamp. In the [long interruption](../../AirStation/History/scd40/outage.txt), six slots filled and the next four readings reached `/latest` only. The sender reported four drops. Adding slots changes the longest pause a client can tolerate. It cannot make an unbounded stall safe. The [separate disconnect experiment](../../AirStation/History/scd40/README.md#longer-run-and-wi-fi-disconnect) used a USB command to drop Wi-Fi and recovered all six readings.

For a receiver that keeps the current WebSocket open during Wi-Fi loss, use [the active disconnect experiment](Flow/README.md). It verifies a failed operation on that socket before reconnecting, verifies the boot again and receives the same oldest row before acknowledging it.

## What the commands promise

| Request | Observable behavior |
| --- | --- |
| `SET 1 -50` | The [shared control model](../control.hpp) accepts an increasing positive sequence and a value from −100 to 100. Any nonzero value lights the LED. Zero turns it off. `APPLIED` includes GPIO input readback. |
| `STATE` | Reports current value and pin, expiry count, last expiry age and number of releases forced by connection changes. |
| `INFO` | Returns a random boot token, session generation, source, internal heap, minimum free stack per task and recorder size in bytes. |
| `START 18` | Requests 1–10,000 readings from the sampler. A running batch or pending history prevents replacement. |
| `READ`, then `ACK 1` | Returns the oldest item. Removes it only after a matching acknowledgement by the session that read it. A reconnect requires another read. |
| `PROGRESS` | Reports first sequence, requested, offered, pending, dropped, running and source error. After a successful drain, rows stored plus dropped must equal readings offered. |

A polling client reads the latest sample and **sensor fault** together. A retry starts a new batch and resets its progress error. The sensor fault survives until the sampler offers a new reading. The [failure trial](Recovery/README.md) exercises this with an SCD40, a deliberately rejected BLE submission and SQLite. Only `./check.sh wifi coexist-faults` links the injected failures.

Use one short, final text frame per request. The [server](main/main.cpp) uses ESP-IDF 6.1.1's [post-handshake callback](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_server/src/httpd_uri.c) for ownership. Even `--probe` takes control. Read `GET /latest` instead for a passive display. It returns `EMPTY error=0` before a reading or `SAMPLE` with boot, sequence, ppm, thousandths of °C and %RH, age in milliseconds and an error code. Only a successful reading advances the sequence.

The LED task checks the 250 ms lifetime once per FreeRTOS tick, independent of the socket and I²C tasks. Time starts after the complete frame arrives. Delays before receipt consume none of this lifetime. Neither GPIO readback nor a board timestamp verifies optical output or motor behavior.

A [shared lock](main/transport.hpp) serializes Wi-Fi disconnect handling with `SET`, `START` and `ACK`. The event handler invalidates the generation and releases any active LED output in the same step. A command already parsed on the old connection must still match the generation at the point of change. Logging, socket writes, waits for I²C and all SQLite work happen outside this lock. A disconnect can still lose the reply to a committed operation.

In [ESP-IDF 6.1.1](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_server/src/httpd_ws.c#L675-L687) the WebSocket sender checks for a negative return from the socket callback. A positive short write can truncate a frame. The send override starts at socket open, including the upgrade reply. After any partial write it tries the remainder without blocking, then fails the request if the socket makes no progress. The [host checks](check.cpp) simulate partial writes, zero progress, a send error and a disconnect between validation and application.

The [SCD4x owner](main/sample.cpp) reports the operation and status over USB, preserves the first failure and completes any pending teardown before opening a new batch. A successful retry needs no reset in the [simulated-bus test](SamplerTest/README.md) or the [unacknowledged I²C transfer on the C6](Recovery/Nack.md). An unwired C6 can exercise probe failures only. Sensor unplug and reconnection still need physical evidence.

The [recorder](main/history.hpp) drops incoming readings when its slots fill (six by default). The latest value still advances. Sequence numbers identify dropped readings even at the end. SQLite commits before the client sends `ACK`. The same boot and sequence can retry with the same data. A conflicting payload raises an error and remains unacknowledged.

## C6 and Raspberry Pi results, 14 December 2026

[Console evidence](results-c6.txt) omits the address. Both images used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, 160 MHz, 4 MB DIO, `-Os`, exceptions and RTTI off. The managed SCD4x driver was 0.3.0. The [C6 lockfile](dependencies.lock.esp32c6) and [S3 lockfile](dependencies.lock.esp32s3) track each build target separately.

| App | Bytes | SHA-256 of tested ELF |
| --- | ---: | --- |
| Generated | 919,712 | `e365747aa99330949e37492b5f260957879b5bd216749bf91123876526b7c647` |
| SCD4x | 945,520 | `0a1c0e959ad966090b5257d6e52d39da5f0e62b329a21f51457d8d1f6495f79d` |

- One initial run and ten repetitions timed 176 LED requests. The 16-request medians ranged from 3.49 to 9.01 ms. The longest observed round trip took 185.56 ms. With the next request held incomplete for 400 ms, the separate monitor recorded expiry ages of 250–256 ms. These are observations at 100 Hz tick rate.
- Each lost acknowledgement led to one duplicate retry. The receiver rejected conflicting data in all 11 runs. The deliberate stalls kept 116 of 198 samples and accounted for 82 gaps. The recovery batches saved all 66 samples.
- A forced Wi-Fi disconnect during a 60-sample batch kept 15 and accounted for 45 dropped. The boot token remained unchanged. The next batch stored 150 of 150.
- The recorder occupied 272 bytes including its latest snapshot and counters. Internal heap minimum reached 297,444 bytes. The largest free block reported at the end of each generated run was 286,720 bytes.
- Three attempts with an unwired bus returned 263 (`ESP_ERR_TIMEOUT`) and zero samples. That checks the probe failure path. It cannot identify the cause of an arbitrary I²C timeout. The [later SCD40 run](../../AirStation/History/scd40/README.md) used the connected breakout.

## S3 Plus and refreshed builds, 14 December 2026

After the shared bench component gained more USB diagnostics, both C6 profiles were rebuilt. The earlier C6 results above retain their original firmware identities. All three new profiles use ESP-IDF 6.1.1, Espressif GCC 15.2.0, 160 MHz, 40 MHz DIO, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off.

| Build profile | App bytes | ELF SHA-256 |
| --- | ---: | --- |
| C6 generated | 925,984 | `b2c372fc61dad0028ca0c260cffe4bb952033243c267970426c80f3c4536d51c` |
| C6 sensor | 951,808 | `fc55b6e20f555ce0a8794608ab2de7547bdd9cb76f7c2e0b7491802a9a231d7c` |
| S3 Plus generated | 792,656 | `09ac4574ee5ad642f5335cdb5b6e409ab806ccbd233d7bb226267e2c9c2a72d1` |

The [ten Plus runs](results-plus.txt) timed 160 LED requests. Per-run medians ranged from 8.04 to 8.99 ms and the maximum reached 40.86 ms. The LED task recorded expiry at 251–259 ms. Each forced outage exercised the duplicate and conflicting payload paths. The stalled batches kept 99 of 180 samples and accounted for 81 gaps. All 60 subsequent readings were stored. Minimum internal heap reached 254,944 bytes and remaining stack minima for HTTP, sampling and expiry were 3,692, 4,248 and 2,296 bytes. Different network conditions and firmware versions limit comparisons between boards.

Six later USB-triggered Wi-Fi disconnects each ended with a successful network probe on the same Plus boot token. Each probe used a new WebSocket connection. The address was omitted from the transcript.

## Sizing the history queue

**How long can the receiver stop acknowledging?** The Plus generated one sample roughly every 100 ms while the C6 polled the latest value over HTTP. A separate Pi receiver saved each row before its acknowledgement. The 6-slot recorder measured 272 bytes. The 16-slot recorder measured 592 bytes. Ten extra pending samples cost **320 bytes of static RAM**. These figures include the latest value and counters.

| Experiment | Six slots | Sixteen slots |
| --- | ---: | ---: |
| Three batches of 24 with a 1 s pause before the first ACK | 56/72 stored | 72/72 stored |
| Three minutes with no artificial pause | [1,793/1,800 stored](../../AirStation/History/viewer/six-slots.html) | [1,800/1,800 stored](../../AirStation/History/viewer/sixteen-slots.html) |

For the controlled pause, [the receiver and independent database query](results-queue.txt) agreed on every missing sequence. On the longer six-slot run [the C6 drew a reading missing from history](../../AirDisplay/README.md#longer-run-with-the-six-slot-sender). On the longer sixteen-slot run the longest measured interval between acknowledgement completions was 655.53 ms. The slowest READ took 518.83 ms, the slowest save 86.87 ms and the slowest ACK 230.78 ms. These maxima need not occur together. The two long runs experienced different stalls. The first run did not measure those intervals.

The comparison used the Plus generated image above and the first 16-slot image, 792,960 bytes, ELF SHA-256 `f4cded6844d8ad3748855480e5b0837e2b2d5910a301fe7afc78f61b4e7a6e90`. A [longer forced outage](results-burst-retry.txt) filled even the larger queue twice. Each run replayed a committed row once, detected a conflicting retry, accounted for two dropped items and then stored all six recovery samples. The [offline replay](replay.py) also verifies the payloads and gaps embedded in both long-run HTML reports.

To reproduce, build both profiles from the workspace root with `./check.sh wifi plus` and `./check.sh wifi plus-burst`. Flash one at a time. Use the [bench setup](../../Bench/README.md) and a separate database per board. Run the corresponding short test three times, then run the long test. Change the IP if necessary.

```sh
# Six slots. The pause must cause accounted loss.
python3 exercise.py "$IP" --acquire 24 --pause-ms 1000 --expect-gaps --db six.sqlite
# Sixteen slots. Any gap fails this check.
python3 exercise.py "$IP" --acquire 24 --pause-ms 1000 --db sixteen.sqlite
# Either profile. Use the database for that profile.
python3 exercise.py "$IP" --acquire 1800 --db "$DB"
```

Use a time budget appropriate to the real sampling rate. Six free slots cover roughly 30 seconds of a five-second source. Existing backlog shortens that margin. When full, the sender rejects new history entries, preserves the oldest queued items and updates the snapshot. These RAM queues cannot survive power loss.

### Shared sensor reader before review 08

The two sensor clients now use the [same 12-second acceptance deadline](../../components/air_reading/include/air_reading.hpp). The receiver times READ, SQLite work and ACK separately for `--acquire`. The profiles below use the same SDK and build flags as the preceding comparison.

| Profile | App bytes | ELF SHA-256 |
| --- | ---: | --- |
| C6 generated | 926,016 | `7f0897893a90dd08021ae563a67d2d842dde934fd372c3d1e707438fc589e507` |
| C6 sensor | 951,936 | `d8f9e4b7af221a4ecbb809d28ac5e64be342cbd85da496311217a28dc71ef922` |
| Plus six slots | 792,688 | `2809055d68e07a1a835dba916097584ac3ddaec97962d1609d50f87611079099` |
| Plus sixteen slots | 792,976 | `60c36a609e1f8cd9dfbafe2d0d59fc71cae5af212dedfd4e7a0133b1e9e5ca4c` |

[All four images in this comparison ran on the bench](results-current.txt). The C6 rejected three unwired probes without publishing, then passed three generated trials and stored 120 of 120 fresh samples. With the C6 out of the display role, the Plus repeated the one-second pause checks. Six slots retained 54/72 and sixteen retained 72/72. Both then passed the disconnect and retry test. On these matched builds the extra slots cost 320 bytes of static RAM and 288 application image bytes.

## What delays the separate display request?

The [Pi measurements](results-serialization.txt) used one WebSocket controller and a separate HTTP client. On the Plus, create at least one generated sample, then run `python3 observe.py "$IP"` on the client. The [observer](observe.py) turns the LED on, sends a STATE query and times GET /latest starting 100 ms into a pause. Each condition ran three times. The first two builds kept both socket timeouts at two seconds. The final diagnostic reduced only the server receive timeout to one second.

| Condition | Original Plus | Candidate Plus | One-second receive timeout |
| --- | ---: | ---: | ---: |
| Wait 1.5 s to read one complete reply | 27.66–28.56 ms | 23.98–41.32 ms | 27.70–61.91 ms |
| Wait 400 ms to send the final two bytes | 327.05–337.83 ms | 325.46–335.84 ms | 326.56–335.94 ms |
| Wait 1.5 s to send the final two bytes | 1,429.68–1,432.31 ms | 1,420.59–1,439.22 ms | 926.96–969.69 ms |

The server could buffer one small reply while the client waited to read. Waiting for the rest of the incoming request held up the other HTTP client. In the one-second diagnostic the server closed the controller connection on all three long sends. Keep the original two-second setting pending a decision on reconnect behavior. HTTP timings were measured by the Pi. They do not identify what caused an earlier C6 timeout or simulate a full send buffer.

The candidate serialized disconnects with command application and checked for short sends. All 48 timed commands, three deliberate retry cycles and 48 readings after a forced Wi-Fi reconnect passed. Short writes were injected in the host tests only. The candidate image was 792,752 bytes (+64), ELF SHA-256 `db3f7b8e29f2b611c76e9dda89f35c3bd79af2b84340ecab5f58dc5eb9311654`. The diagnostic differed only in `config.recv_wait_timeout`, ELF SHA-256 `098bf42213e9cab4df444e9ca1ef41668a83747c3eeccdf2b11103d7480d349c`.

## Builds after review 08

All four profiles below ran on the powered Deck hub with ESP-IDF 6.1.1 and the same optimization and language flags as the earlier measurements. Each log starts a board section with the flashed ELF digest. Deltas include all follow-up changes to that profile, relative to the shared-reader table above.

| Profile | App bytes | Change | Result |
| --- | ---: | ---: | --- |
| C6 generated, six slots | 926,304 | +288 | [94/96 stored](results-followup-loss.txt) and [96/96 on a fresh boot](results-followup.txt) |
| C6 SCD4x | 952,480 | +544 | [Three unwired probes](results-followup.txt), all reported 263 with no invented reading |
| Plus, six slots | 792,880 | +192 | [96/96 stored](results-followup.txt) |
| Plus, sixteen slots | 793,168 | +192 | [72/72 stored](results-followup-burst.txt) over three one-second pauses, then a retry test |

For each six-slot generated run use `python3 exercise.py "$IP" --repeat 3` followed by `python3 exercise.py "$IP" --acquire 96`. For sixteen slots use three separate `--acquire 24 --pause-ms 1000` calls followed by `--repeat 1`. Use the sensor build on the bare C6 for three separate `--expect-missing` calls. Use a fresh boot for each profile. The automatic replay checks the same sequence, including the failed run.

In the first C6 acquisition, the longest READ took 700.53 ms and the longest gap between ACKs was 799.38 ms. The receiver missed sequences 112 and 113 with no deliberate pause. The repeat's longest ACK interval was 187.23 ms. The six-slot budget at ten readings per second can be exhausted in ordinary operation on this bench. Size the queue for the source rate and observed stalls. Keep a way to explain losses even after increasing capacity.

## Sustained LED control

**The ten-minute run missed its timing target.** The [Pi sender](hold.py) sent 60 percent at nominal 100 ms intervals, waiting for each reply and skipping missed periods. It then explicitly sent zero and verified the off pad and unchanged boot. Place `hold.py` and `exercise.py` together on the client and run only `python3 hold.py "$IP" --seconds 600`. A late round trip or local expiry makes this command exit with an error.

The [Plus recording](results-hold.txt) ends at the summary. Of 6,000 scheduled updates, 5,880 were accepted and 120 were skipped. Median round trip was 9.52 ms, maximum 1,402.57 ms, with 18 at or above 250 ms. The board counted **24 local expiries**. The longest interval between client sends was 1,500.02 ms. The log includes every round trip of at least 100 ms and one row per 600 accepted writes. Its [replay](test_hold.py) checks the recorded failure, skipped periods, late counts and explicit release. The median and expiry count come from the summary.

### Where was the delay?

For the separate [three-minute C6 trial](results-receipt.txt), an [instrumentation patch](receipt.patch) included the device receive time and expiry count in each reply. The app grew by 32 bytes to 926,336 bytes. The regular client expects the original wire format. Apply the patch only to a disposable copy of the workspace, from this directory with `patch -p1 < receipt.patch`, then build the generated C6 image. Flash that image separately. Use `python3 receipt.py --host "$IP" --seconds 180` with `exercise.py` beside it. Prepend the bench's matching `FLASH verified elf=…` line to a saved capture. Replay with `python3 receipt.py --replay results-receipt.txt`.

The [diagnostic](receipt.py) recorded each send and reply against the Pi clock and each receipt against the C6 clock. Take differences on the same clock. No synchronization is assumed. The two trials overlapped for part of the run. Other bench activity varied, so this is unsuitable for ranking boards or protocols.

- The Pi sent 1,771 nonzero commands, skipped 29 periods and sent a final zero. The C6 recorded five expiries.
- The five commands with round trips of at least 250 ms arrived **98–176 ms** after the previous command. The long receipt gaps happened later. The largest occurred between writes 21 and 22. Number 21 arrived after 100 ms, its round trip took 1,210.36 ms, and the next command arrived 1,300 ms later.
- The five receipt gaps at or above 250 ms corresponded to expiries before writes 22, 86, 680, 977 and 1,275. The diagnostic cannot locate the delay within the network or receiving software.

Waiting for a reply before the next send can interrupt a continuous output even when the delayed exchange started with a timely receipt. Keep the local expiry. Before changing the transport, decide how to reject a command already too old on arrival and how to bound outstanding work. These tests exercise only an onboard LED.
