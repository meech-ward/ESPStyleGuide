# Air readings on the XIAO round display

This second XIAO ESP32-C6 reads [the sender's latest measurement](../Control/Wifi/README.md) with one second between completed requests and the next poll. Tap anywhere to cycle through CO₂, temperature and humidity. The display can skip intermediate readings. The SQLite receiver still accounts for every observation.

![Host rendering of three live pages and stale, offline and waiting states](preview.png)

The preview runs the same [drawing code](main/gauge.cpp) on the host. The [fitted C6](#round-screen-on-the-deck) completed both fixture and SCD40 checks. The operator confirmed the air monitor looked correct. The [guided test](#guided-touch-and-color-check) then verified physical interaction and color order.

This display and the [BLE subscriber](../AirBle/README.md) share [air::Snapshot](../AirStation/snapshot.hpp). The [rebuilt display on the same sensor](../Control/Wifi/Flow/README.md#shared-snapshot-retest) covered an active Wi-Fi disconnect, two offline polls and recovery on a later sequence.

## Choose a profile

From the workspace root, build for the confirmed 4 MB XIAO C6. These commands do not flash. Use the matching image under `Examples/AirDisplay/.build/` with the [bench tool](../Bench/README.md). Connect the screen only with USB unplugged. No coin cell or SD card is needed for these tests.

| Command | Output directory | Purpose |
| --- | --- | --- |
| `./check.sh display touch` | `esp32c6-touch` | Guided taps, hold, slide and color check with USB diagnostics |
| `./check.sh display demo` | `esp32c6-demo` | Standalone round display and touch checkout, no radio or sensor needed |
| `./check.sh display panel-fixture` | `esp32c6-panel-fixture` | Fitted screen with HTTP test server on port 8110 |
| `./check.sh display panel` | `esp32c6-panel` | Fitted screen reading the sensor station on port 80 |
| `./check.sh display panel-trace` | `esp32c6-panel-trace` | Same panel, with boot and rendered measurements for [paired replay](../RoomMonitor/Trial/README.md) |
| `./check.sh display panel-timing` | `esp32c6-panel-timing` | Alternate 1,200 and 2,000 ms HTTP timeouts in [four-poll blocks](../RoomMonitor/Trial/Bench.md#when-did-the-display-lose-contact) |
| `./check.sh display panel-reuse` | `esp32c6-panel-reuse` | [Compare new and persistent connections](#compare-new-and-persistent-connections) with a fixed timeout |
| `./check.sh display fixture` | `esp32c6-fixture` | Original auto detection, headless fixture on a bare C6 |
| `./check.sh display` | `esp32c6` | Original auto detection, port 80 |

For the [offline demo](main/demo.cpp), expect a short pass through temperature and humidity, then **812 PPM** with a mint arc and a DEMO label. Three distinct taps should move to peach **21.7 DEG C**, blue **45.8 % RH**, and back to CO₂. USB reports the page, cumulative tap count and firmware digest every two seconds. All values are fixed examples. The display does not measure the air in this mode.

## Prepare two boards

1. Leave the sender's [SCD4x](../AirStation/README.md#bench-setup) on its own I²C bus, or start with generated samples on the C6 or S3 Plus. Only the display needs a C6 with headers.
2. Disconnect power before fitting the [round screen](https://wiki.seeedstudio.com/get_start_round_display/) to the display C6. Orient the USB connector outward, enable the D6 backlight switch where fitted and leave the SD slot empty. Use USB power.
3. From the workspace root, run `./Examples/AirDisplay/check.sh` offline. Add `--preview` for a 720×480 PPM in the example's `.build/` directory. Use `./check.sh display panel` in the [active SDK](../../README.md#run-the-checks) to build `.build/esp32c6-panel` for the fitted display. Identify each board separately before flashing. The display uses the large single-app partition table.
4. Join both boards to the isolated test network with the [bench component](../components/bench_wifi/bench_wifi.cpp). Send `SOURCE <sender IPv4>` over the display board's USB console. A source change clears the previous snapshot. Set the source again after reset. Send `SOURCE 0.0.0.0` to stop polling.
5. On a host that can reach the sender, run `python3 exercise.py "$IP" --acquire 180 --db readings.sqlite` from [Control/Wifi](../Control/Wifi/README.md) for about 18 seconds of generated data. For a real sensor, start with `--acquire 6`. Keep the display running after the last reading and check for **STALE** after 12 seconds. Start a new batch to recover.

The display uses HTTP GET `/latest` on port 80. It never opens a command WebSocket or consumes the sensor's history queue. Polling counts an unchanged sequence only once. Age includes the complete request time, a conservative estimate that can overstate age by up to a request round trip. The shown age saturates at one day. A fresh sample from a new boot can restart at sequence one.

## Compare new and persistent connections

**Keep a fresh connection for the one-second panel.** With the two 4 MB XIAO C6s on the isolated network, reusing TCP cut the number of connection events by 91% and barely moved typical request time. A fresh connection releases the monitor’s server slot during the pause. A similar decision about [consecutive HTTPS writes](../OfflineStorage/Burst/README.md) needs its own timing.

| Policy over 20 cycles | Connect events | Live / attempted | Median open and send | Median header wait | Median successful GET | p95 successful GET |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh | 475 | 473 / 480 | 24.72 ms | 215.22 ms | 244.56 ms | 316.01 ms |
| Reuse up to 12 | 42 | 477 / 480 | 1.94 ms | 238.93 ms | 244.78 ms | 310.37 ms |

The columns are separate distributions over successful calls. Don’t add their medians. Within each 48-poll cycle compute the difference between the two median GET times. Reuse minus fresh ranged from −9.86 to +17.60 ms with a median of +0.80 ms. The header wait includes time until data arrives. These timings cannot identify a particular network or scheduling cause.

Of 438 polls starting on a retained connection, 435 succeeded without a new connection event. Three failed waiting for headers. Five fresh attempts failed on open and two while fetching headers. Each failure selected `OFFLINE` once and the next poll was live. The counts are small. Use [controlled interruptions](Reuse/Recovery.md) to check recovery independently.

[USB rows](Reuse/results/panel.txt) · [Full report](Reuse/results/expected.json) · [Images](Reuse/results/images.txt). The ordinary monitor had no recorder selected and the BLE console was disconnected. An earlier setup attempt did not confirm the source and produced no measured polls. After provisioning, the capture covered polls 1–960 on one monitor boot. Run `Examples/AirDisplay/check.sh` to replay it.

### Repeat the comparison

Use `./check.sh display panel-reuse` on the fitted C6 with [Room Monitor](../RoomMonitor/README.md) serving `/latest`. Follow the USB setup above. Capture both `FETCH` and `DISPLAY` rows from the first request, including failures. Leave the source and other clients unchanged through several 48-poll cycles. Keep any partial cycle separate. A new source or replacement HTTP client restarts the count.

The [trial](main/reuse.hpp) runs four blocks of 12 requests in order. It opens a fresh TCP connection per request in blocks one and four. Blocks two and three each start cold, then try to carry a persistent connection across requests. Every block closes on its last poll. All four use the same one-second pause and 1,200 ms timeout per I/O operation. Only a complete, valid reply on a [persistent connection](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/include/esp_http_client.h#L994-L1001) can leave that connection open. A failed poll goes to the display immediately. The next poll gets a fresh connection. There is no second GET within a poll.

| `FETCH` field | Interpretation |
| --- | --- |
| `n`, `mode`, `timeout_ms` | Poll number starting at one, planned policy (`fresh` or `reuse`) and per-operation timeout |
| `carried`, `kept` | Whether the preceding poll left the transport open, and whether this poll elects to do so. The server can close between polls. |
| `connects` | Count of [synchronous HTTP_EVENT_ON_CONNECTED callbacks](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/esp_http_client.c#L1692-L1760) on this poll. A successful reply with `carried=1 connects=0` demonstrates reuse. A failed first connect can also return zero. |
| `open_us`, `headers_us`, `body_us`, `total_us` | [Measured calls](main/latest.hpp) to open and send headers, fetch headers and status, then read the body and check completeness. Their sum excludes parsing the measurement, cleanup, logging, drawing and the pause. Skipped phases report zero. Header fetch may receive part or all of the body. |
| `status`, `result` | HTTP code or zero without complete headers. `offline` covers open or header failure and non-200 replies. `invalid` covers bad length, incomplete or malformed data and contradictions with the retained reading. A valid empty response or sensor fault still counts as `ok` for the HTTP client. |

Compare all attempts per policy before looking at the subset that actually reused a connection. Count each `FETCH` once, even if the display redraws during a wait. Check for a later live poll after every failure. Record the other clients and restarts. A persistent client occupies one of the monitor's five HTTP session slots between polls. These measurements cannot establish why packets were delayed or when a person saw the display change. The [host test](check_fetch.cpp) uses a fake client to check block boundaries, callbacks, cached bytes, short replies, server refusal of persistence and a dead connection. It runs in `./Examples/AirDisplay/check.sh`.

On the Linux USB host, use a fresh panel boot with Wi-Fi joined and the source unset. Keep [bench.py](../Bench/bench.py), [run.py](../OfflineStorage/Endurance/run.py) and [capture.py](Reuse/capture.py) together if there is no checkout. The capture command selects the live sensor address and ends after 20 complete cycles. Follow with [two controlled disconnects](Reuse/Recovery.md) on the same boot to check whether both policies recover. Run [the checker](Reuse/report.py) from the repository root on the development host with a copy of the capture.

```sh
python3 -Bu capture.py --id "$panel" --source "$sensor_ip" --cycles 20 --log panel.txt
python3 -B Examples/AirDisplay/Reuse/report.py panel.txt --cycles 20
```

## Test before fitting the display

Run `./Examples/AirDisplay/build.sh fixture` for the alternate `.build/esp32c6-fixture` image. Its source port is 8110. On a host reachable over the test Wi-Fi, run `python3 fixture.py "$LOCAL_IPV4" --cycles 4`. On the C6 send `SOURCE <same IPv4>` over USB. The [fixture](fixture.py) serves 16 replies per cycle. Four cycles followed by 14 offline polls end at poll 78.

| Input | Expected screen |
| --- | --- |
| No reading | WAITING with dashes |
| Sample, aged sample, then the same ID with an artificially younger age | LIVE followed by STALE twice |
| Incomplete sample, then changed payload under the same ID | BAD DATA with the previous reading |
| HTTP 503, then an empty sensor response with an error | OFFLINE with the previous reading, then SENSOR with no reading |
| Good sequence two, then the same SAMPLE with error 263 | LIVE with 770 ppm, then SENSOR retaining 770 ppm and its age |
| Same reading during a retry, then a short body | SENSOR with increasing age, then BAD DATA retaining sequence two |
| Valid sequence three, then a 240-byte body | LIVE with 781 ppm, then BAD DATA retaining sequence three |
| Valid sequence four, then sequence one under a new boot ID | LIVE with 792 ppm, then LIVE with 812 ppm |
| Server stopped | OFFLINE with retained value and increasing age |

The sender only returns EMPTY before its first reading on a boot. Both empty forms clear the prior identity. A transport error retains the reading and its age. The [failure trial](../Control/Wifi/Recovery/README.md) exercises the different case where the sender returns a valid retained sample with a fault. Earlier fixture captures used a different contract. Use `--archived-16` for those 16-step captures or `--legacy-fixture` for the 14-step version.

For an automated run, start the server before setting a source on a fresh headless C6. Capture USB output through the last request and a few more polls. From the workspace root run `./Examples/AirDisplay/check.sh --fixture /absolute/path/to/capture.txt 4` with the same cycle count. Keep the page on CO₂. A tap changes the image.

The USB log reports the selected page, sequence, age, most recent drawing time, stack headroom and internal memory. With auto detection, a missing touch acknowledgement skips SPI initialization and hashes the rendered pixels for comparison with the host. The explicit panel profiles start SPI regardless of the touch response and use a zero placeholder for that hash. A successful touch probe alone cannot confirm that the LCD works.

The `panel-trace`, `panel-timing` and `panel-reuse` profiles add the boot ID, CO₂, temperature and humidity from the view. A transport failure can report an old sequence and its old values alongside OFFLINE. A timer redraw can reuse a poll number. Use the [USB comparison](../RoomMonitor/Trial/README.md) to count distinct measurements and the [timing script](../RoomMonitor/Trial/timing.py) to count HTTP attempts. In `panel-timing`, timing starts before opening the connection and stops after the body check, before close and the inter-poll sleep.

## Hardware and costs

The [Seeed reference](https://github.com/Seeed-Studio/Seeed_Arduino_RoundDisplay/blob/main/src/lv_xiao_round_screen.h) defines the [XIAO pins](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/), the 20 MHz SPI setting and the CHSC6X five-byte touch report. This implementation uses [Espressif's GC9A01 component](https://components.espressif.com/components/espressif/esp_lcd_gc9a01/versions/2.0.4) directly.

| Signal | XIAO | ESP32-C6 GPIO |
| --- | --- | --- |
| LCD CS, DC, backlight | D1, D3, D6 | 1, 21, 16 |
| SPI clock, MOSI | D8, D10 | 19, 18 |
| Touch SDA, SCL, interrupt | D4, D5, D7 | 22, 23, 17 |

The [panel task](main/panel.cpp) reuses one 240×10 RGB565 strip of **4,800 bytes**. A full 240×240 buffer would occupy 115,200 bytes. The task waits for each DMA completion before reusing the strip. A missing completion halts drawing and keeps the memory alive. The server is polled by a separate task, which overwrites one queued snapshot. The display retains its own last reading. Touch is polled between frames with a 120 ms release interval.

For the first physical run, check orientation, color order, each page and tap behavior. Compare drawing time with and without transfers, then repeat the fixture with Wi-Fi loss. A completed SPI transfer establishes that bytes left the controller. Measure touch-to-light latency separately when needed.

## Guided touch and color check

![Nine screens from the same renderer as the guided test](touch.png)

Build `./check.sh display touch` and flash the selected 4 MB display C6 with [the USB bench tool](../Bench/README.md#know-which-board-will-change). The test starts automatically, without network provisioning. No changes to the sensor, SD slot or RTC battery are needed. The test stays on its final screen until REPEAT or reset. To return to the air monitor flash `panel`, provision it and select the sender again.

1. Tap the gold dots in order. Lift between taps. The first three positions resolve swapped or mirrored axes. The last two check the resulting mapping. Touch coordinates are in display pixels with the text upright.
2. Hold the center dot until the bar fills, then lift. Slide from the left dot to the arrow without lifting. On a retry, lift and try again.
3. Read the swatches from left to right. Press YES for red, green, blue in that order or NO to flag a mismatch. The firmware records the operator's choice. It cannot measure color accuracy.
4. Monitor the USB console at 115200. A `TOUCH event` records a new contact or a transition. Repeated `TOUCH step` rows retain the five accepted points, completion status and counters even if the console opens late. Coordinates and the axis choice live in RAM for this run only.

**14 December 2026.** The [physical trace](results-touch.txt) and operator both reported TOUCH OK and COLORS OK. The screen used the original SPI orientation. The surviving transform was identity (`mask=01`). The table compares accepted taps to targets. It includes finger placement and cannot isolate sensor error.

| Position | Requested x, y | Observed x, y |
| --- | --- | --- |
| Center | 120, 120 | 123, 116 |
| Top | 120, 42 | 123, 51 |
| Right | 198, 120 | 190, 120 |
| Bottom | 120, 198 | 123, 188 |
| Left | 42, 120 | 31, 120 |

The first bottom tap landed outside the 28-pixel radius. The first slide crossed the vertical boundary. Both succeeded on retry. The device timed an 800 ms hold and a 1,180 ms slide. The final YES contact landed at 74, 176. The gesture trace ends at the first completed result draw. Two later status lines check the retained result. At each console reopen, the incomplete leading heartbeat was omitted.

The startup probe of address `0x2e` returned `ESP_ERR_NOT_FOUND`. Through the first result draw the C6 performed 251 successful reads, including 242 one-point reports and nine empty reports. No read failed or returned an invalid point in that interval. [ESP-IDF's probe](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/peripherals/i2c.html#_CPPv416i2c_master_probe23i2c_master_bus_handle_t8uint16_ti) uses a write address. [Seeed's driver](https://github.com/Seeed-Studio/Seeed_Arduino_RoundDisplay/blob/main/src/lv_xiao_round_screen.h#L117-L174) reads five bytes on an active-low interrupt. The difference between those operations matters here. The test does not identify the cause of the failed probe.

Two later observations, at 150.123 and 157.623 seconds of uptime, both showed 256 successful reads, 245 points, one rejected report and zero I²C errors. The extra report arrived after the color choice. The app still showed ten contacts and the same result. The logger retained only the most recent packet, so the rejected bytes and cause are unknown.

The [input path](main/panel.cpp) counts D7 falling edges in the interrupt and performs reads on the owner task. The DMA completion keeps its own task notification. An edge does not represent a separate tap. The [gesture state machine](main/touch_test.hpp) waits for 140 ms of quiet before accepting another contact. This is the dedicated test profile. The normal air monitor uses a simpler page-change poll.

The 212,432-byte test app used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off. It shares the [drawing primitives](main/canvas.hpp) and 4,800-byte DMA strip with the air monitor. Run `./Examples/AirDisplay/check.sh --touch-preview` for the [host suite](check_touch.cpp), [USB replay](check_touch.py) and `.build/touch.ppm`. The replay checks the recorded transitions and endpoints. The host test supplies intermediate hold and slide samples, including all eight axis transforms.

## Round screen on the Deck

**14 December 2026.** The original image selected headless mode on a C6 with the round board fitted. The [fitted profile](main/panel.cpp) starts the SPI panel independently and attempts a five-byte touch read when D7 goes low, following [Seeed's driver](https://github.com/Seeed-Studio/Seeed_Arduino_RoundDisplay/blob/main/src/lv_xiao_round_screen.h). It draws SET SOURCE before it waits for Wi-Fi. USB reports startup measurements when a source is selected. `draw_us` is the last completed draw, so unchanged pages can repeat a previous time.

On [three demo boots](results-panel-demo.txt) and the fixture boot, a probe of touch address `0x2e` returned `ESP_ERR_NOT_FOUND` while the [onboard PCF8563](https://wiki.seeedstudio.com/seeedstudio_round_display_usage/) at [seven-bit address `0x51`](https://www.nxp.com/docs/en/data-sheet/PCF8563.pdf) acknowledged. This was an address check only. It says nothing about timekeeping, battery retention or whether the touch controller can answer a read after a tap. The three demo boots were one flash followed by two USB resets. Neither an SPI completion nor a touch address probe establishes the optical result.

### Physical SCD40 on a second C6

The [paired capture](../AirStation/History/scd40/display.txt) contains 137 polls. Nine returned WAITING, 120 LIVE and eight STALE. The panel code saw sequences 1–28 including all four missing from the [Pi database window](../AirStation/History/viewer/scd40.html). After 12 went stale, 13 restored LIVE. The final reading went stale at age 12 s. No page changes were recorded.

Run `python3 -B Examples/AirStation/History/check_paired.py` at the workspace root to check [the panel states](real_station.py) against the replayed receiver history. The source boot comes from the operator’s capture annotation. The panel emits sequence, age and draw timing. It does not report the pixels or the values a person sees. The touch probe again returned `ESP_ERR_NOT_FOUND` at startup. During a [later Wi-Fi disconnect](../AirStation/History/scd40/drop-panel.txt), the panel retained 88 as OFFLINE through a timeout and recovered with 89 on the next poll.

### Reproduce the physical HTTP checks

Build and flash `panel-fixture`, then join the test network. Run each Python server on the Pi with its test interface address as `$LOCAL_IPV4`. Wait for the ready line before sending `SOURCE <Pi IPv4>` over USB. Leave the CO₂ page untouched during capture. Between runs send `SOURCE 0.0.0.0`, wait for SET SOURCE and let the previous request finish. Keep the flash digest, server request rows, and USB DISPLAY rows in that order. Retain any device failures.

| Pi command | Capture | Result |
| --- | --- | --- |
| `python3 fixture.py "$LOCAL_IPV4" --cycles 4` | [64 replies + 14 offline polls](results-panel.txt) | All 78 state, age and sequence checks passed. First 64 draw times ranged from 54.376 to 74.254 ms with a median of 57.881 ms. |
| `python3 station_fixture.py "$LOCAL_IPV4"` | [72 simulated station replies](results-panel-station.txt) | Five-second sample cadence. Five SENSOR, ten STALE, four OFFLINE, four WAITING and 49 LIVE polls. The retained reading reached STALE at 12 seconds. A fresh boot restarted at sequence one. |

Run `./Examples/AirDisplay/check.sh` from the root to replay both, including [the separate station checks](validate_station.py). For a stable visual test, `station_fixture.py "$LOCAL_IPV4" --live 60` serves 60 polls. The simulated server does not need a physical SCD4x.

The fitted fixture measured 1,063,392 bytes and the offline demo 211,200 bytes. The two HTTP captures came from the same image and boot. After adding the separate demo target, the rebuilt fixture retained identical flash payload bytes except the ELF digest and image checksums. The recorded digest is preserved in each capture. The tests check SPI completion and state on the device. The host verifies pixel hashes separately on the headless image.

## Build and host checks, 14 December 2026

The original auto-detect profiles linked with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off, 160 MHz and 4 MB DIO flash. [Dependencies](dependencies.lock) include GC9A01 2.0.4. Both images use the large factory partition. The regular 1 MiB app partition would be too small. The linker map attributed 4,816 bytes of static RAM to `panel.cpp`, including the strip, and 3,592 bytes of flash with zero static RAM to `gauge.cpp`. Driver allocations, task stacks and networking need additional memory.

| Profile | Port | App bytes | ELF SHA-256 |
| --- | ---: | ---: | --- |
| Station | 80 | 1,063,376 | `356c2ca95b0c4b7ab5710dc6f7d12ff04fe1f496562108b247baa0dc858d6478` |
| Fixture | 8110 | 1,063,392 | `82558b4a1d5e8ad9ac6098b9985d0b23dc5319ce40352867842c47403664dd5a` |

The [host checks](check.cpp) cover malformed payloads, numeric limits, equal IDs, conflicting data, old sequences, source restarts, freshness boundaries, repeated touch input and six image fingerprints. The preview also ran under AddressSanitizer and UndefinedBehaviorSanitizer. The original 14-step fixture replayed all HTTP responses on loopback, including a deliberate short body. The two [failed batch steps](#failed-batch-after-a-good-reading) were added later.

## An idle heartbeat during a reboot

In the [combined reboot run](../Control/Wifi/Coexist/README.md#a-watch-that-survives-a-sensor-reboot), the gauge cleared the old value at poll 16. A second WAITING at poll 21 reported the same zero age because no reading existed to age. The next request timed out. The [replay](replay.py) only accepts such a repeat at an explicitly expected empty poll. A redraw cannot change the measurement.

## An unread HTTP body affected the next request

The [first physical C6 run](before-clear.txt) reported OFFLINE on a 503 with a response body. Its next valid sensor error was misclassified as BAD DATA. The following request hit a cached-buffer assertion and the board restarted. That original fixture image measured 1,063,152 bytes.

[ESP-IDF 6.1.1 can cache body bytes while reading headers](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/esp_http_client.c#L354-L383). Closing the transport leaves those bytes on the handle. After every request, [the receiver](main/latest.hpp) calls [`esp_http_client_clear_response_buffer`](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/protocols/esp_http_client.html) before the next request, even if the connection stays open. The check also rejects a short body even when its contents look like a valid sample.

## Headless C6 bench results, 14 December 2026

The receiver used the two images above. Both runs used actual Wi-Fi and the full drawing code. No round display was attached. The [offline replay](replay.py) runs in `check.sh` with Python 3 and the host C++ compiler. It redraws expected frames from the requested inputs and reported ages, then compares each fingerprint with the one emitted by the C6.

| Run | Observations |
| --- | --- |
| [Pi fixture on port 8110](results-fixture.txt) | Four cycles of 14 requests. The original replay accepted all 56 responses. It expected the wrong value on three WAITING pages, as documented below. The 503 led to OFFLINE, SENSOR and LIVE in order each time. Both bad lengths led to BAD DATA followed by LIVE. Another 14 polls after shutdown retained the final sample and showed OFFLINE. |
| [S3 Plus sender on port 80](results-station.txt) | The Pi recorded all 340 generated readings across batches of 180, 60 and 100. The C6 independently showed 31 distinct sequence numbers including one from before the run. All 52 poll fingerprints matched. There were 44 LIVE, 7 STALE and 1 OFFLINE. |

Sequence 420 stayed LIVE at 11 seconds and turned STALE at 12. The next batch restored LIVE with sequence 432. A connection timeout at poll 37 retained sequence 480 while showing OFFLINE. Poll 38 restored LIVE with that same sequence aged four seconds. The display skipped intermediate readings while the Pi acknowledged every sample. The [S3 Plus sender](../Control/Wifi/README.md#s3-plus-and-refreshed-builds-14-december-2026) ran its generated profile.

The 56 fixture render times including fingerprinting had a median of **11.11 ms** and a maximum of 25.13 ms. Minimum recorded stack headroom was 4,712 bytes for the main task and 4,648 bytes for the worker. The lowest logged free internal heap was 294,936 bytes. The largest DMA block stayed at or above 270,336 bytes. These times exclude SPI transfers and panel response.

### Empty responses after a prior reading

The [original fixture](results-fixture.txt) retained 812 ppm on WAITING at polls 15, 29 and 43. The old replay expected the retained value after the first cycle. [The negative test](reject_stale.py) now rejects all three. A successful EMPTY clears the sample, age and prior identity. An EMPTY with a sensor error also clears the previous value. A transport failure or a SAMPLE with a sensor error keeps the value and its age. EMPTY carries no boot ID, so this test verifies an empty response after a reading without claiming a physical reset.

The [repeated C6 run](results-cleared.txt) used the same four fixture cycles followed by 14 offline polls. All 70 states and hashes matched the revised replay. All four WAITING pages had sequence zero, age zero and hash `71868e5c`. The fixture app measured 1,063,408 bytes (+16). ELF SHA-256 `00675deca5df8a0239135cd3c17896381e9f060a39b72d7a0a1ba22c0da4ef5d`. The later [fitted panel run](#round-screen-on-the-deck) checks SPI drawing. The [guided run](#guided-touch-and-color-check) covers touch separately.

### Failed batch after a good reading

The [Wi-Fi sender](../Control/Wifi/main/main.cpp) can return a successful measurement and the status of a subsequent failure in the same response. The current sender clears the outstanding fault when a fresh measurement arrives. Starting a batch resets only its progress error. A LIVE label means the last sample is under 12 seconds old and the latest reply was successful. Check the boot token and sequence to determine whether a new measurement arrived.

The [updated panel run](results-panel-recovery.txt) on 14 December 2026 covered four complete cycles and 14 offline polls. Each EMPTY error cleared the value and displayed SENSOR with sequence zero. In each cycle both faulty reports for sequence two kept SENSOR until BAD DATA on the short response. The next complete reading, sequence three, restored LIVE. All 78 state and ID checks passed. These are SPI completion and software observations. The separate [guided run](#guided-touch-and-color-check) covers the operator's visual and touch checks.

The [earlier 16-step fixture recording](results-sample-error.txt) used the same 1,063,408-byte headless C6 firmware as the previous run. The Pi generated the HTTP replies. All four cycles rendered 770 ppm on sequence two, then SENSOR at age two seconds for the same sample with error 263, then LIVE at age three seconds when the error cleared. A later sequence advanced to 781 ppm. All 64 replies and 14 offline polls matched the host renderer. The median drawing time for the 64 replies was 9.91 ms including hashing. Minimum stack headroom was 4,712 bytes for the main task and 4,648 for the worker. The [host test](check.cpp) also checks all three pages and expiry when the retry claims a younger age. The [physical pair](#physical-scd40-on-a-second-c6) exercised successful readings and stale recovery. The failed sensor batch in this test came from the fixture.

The replay rejects malformed rows, decreasing poll numbers, panic and restart markers and rising minimum-free stack counts. A heartbeat can repeat the last poll while a request is in flight. It must keep the sample, increase its age, and retain the state except when LIVE crosses the stale boundary. The replay redraws those heartbeats too. The [damage tests](test_replay.py) include a contradictory duplicate and a modified heartbeat hash. Use the default replay for the current fixture and `--legacy-fixture` for the archived 14-step sequence.

### How long can an HTTP poll take?

The [Pi delay fixture](delay_fixture.py) sent two sets of seven replies to the same [panel worker](main/main.cpp), which sets `timeout_ms = 1200`. Each reply used a new sequence and an age of zero. In both sets the [C6 observations](results-panel-delays.txt) followed the same pattern.

| Pi delay | Pi request IDs | C6 observation |
| --- | --- | --- |
| Wait 1,700 ms before sending headers | 2, 9 | OFFLINE retained ID 1 or 8. The next immediate response recovered at 3 or 10. |
| Send headers and 16 body bytes, then wait 1,700 ms | 4, 11 | LIVE with the new ID and a displayed age of one second |
| Wait 750 ms before headers, then 750 ms before each body part | 6, 13 | LIVE with the new ID and a displayed age of two seconds. The Pi measured 2,252 ms to finish each local write sequence. |

The Pi completed its local writes even for the two replies the panel missed. The C6 recorded 16 polls including two after the server exited. It redrew the previous value eight more times as it aged while the worker was waiting. Pixels and human input during these waits were unobserved.

In [ESP-IDF 6.1.1](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/esp_http_client.c#L1455-L1478) a timed-out read can return bytes already read. [The response helper](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/esp_http_client.c#L2190-L2201) can then read again. The exact split depends on delivery. A timeout on an I/O operation does not bound the whole poll. Here the UI owns aging separately and counts the whole request toward the sample's age. Keep a separate end-to-end deadline if late completion is unacceptable. This controlled experiment cannot explain the unplanned timeouts during [sensor recovery](../Control/Wifi/Recovery/README.md).

To repeat, use the fitted `panel-fixture` profile. Keep `fixture.py` alongside `delay_fixture.py` on the Pi. Clear the source, run `python3 -Bu delay_fixture.py "$PI_IP"`, set the source to that address and keep the CO₂ page untouched through poll 16. Clear the source again. [The archive tests](test_delays.py) validate both schedules, including changed reply order, timing and missing observations.

### Why the first few polls used more heap

The station opens a TCP connection per poll. Its free heap initially fell by roughly 212 bytes per request and settled near 292,804 bytes around poll 16. The compiled `tcp_pcb` structure takes 208 bytes. This pattern fits TCP connections remaining in TIME_WAIT. This build sets `CONFIG_LWIP_MAX_ACTIVE_TCP=16` and `CONFIG_LWIP_TCP_MSL=60000`.

The bundled lwIP [caps TCP control blocks](https://github.com/espressif/esp-lwip/blob/c6f2f878e7b0f86033214b85547d579be43351e3/src/core/memp.c#L257-L267) and can [retire the oldest TIME_WAIT entry](https://github.com/espressif/esp-lwip/blob/c6f2f878e7b0f86033214b85547d579be43351e3/src/core/tcp.c#L1856-L1865) to admit a new connection. Without further traffic, [normal expiry](https://github.com/espressif/esp-lwip/blob/c6f2f878e7b0f86033214b85547d579be43351e3/src/core/tcp.c#L1451-L1467) takes about 120 seconds. Compare steady polling and an idle period longer than that interval before diagnosing a leak.

### Longer run with the six-slot sender

**The receiver failed the no-loss check.** In the [1,800-reading run](results-soak.txt), SQLite contained 1,793 samples from sequence 581 through 2,380. The seven missing sequences were 630–633, 1,227 and 1,524–1,525. The [receiver](../Control/Wifi/exercise.py) reconciled this count with the firmware's dropped count before reporting unexpected loss. A separate read-only query confirmed all four contiguous ranges in the capture and verified the payloads of the stored rows against the generated values.

The C6 showed sequence **1,525** at poll 128 even though it was missing from SQLite. The sender updates its latest value even when there is no room in history. A fresh display can therefore coexist with lost records. Monitor the recorder's drop counter independently.

The first line of the display log was truncated. The [replay](replay.py) starts at poll 55 and ends at 207. All 153 complete polls matched the expected frame fingerprints for 143 distinct sequences. Polls 79 and 103 each had an extra heartbeat. The last reading stayed LIVE through 11 seconds and became STALE at 12. Median drawing time across the polls was 11.83 ms, including hashing. The lowest free internal heap across the capture was 290,964 bytes during a heartbeat.

After `SOURCE 0.0.0.0`, the C6 cleared the page and emitted 98 idle heartbeats about 1.5 seconds apart. Free internal heap rose from 292,832 to 295,080 bytes on the second heartbeat, then began increasing again on heartbeat 69. It held at 298,500 bytes for the last 17 heartbeats, a gain of **5,668 bytes** from the first. The largest DMA block grew from 270,336 to 278,528 bytes. The delayed increase of 3,420 bytes is close to the 3,392 bytes expected for 16 blocks of 212 bytes. These are sampled heap counters. They cannot attribute individual allocations.

### Longer run with sixteen slots

The [Plus recorder comparison](../Control/Wifi/README.md#sizing-the-history-queue) repeated three short batches and a separate 1,800-reading run. The [C6 capture](results-burst.txt) includes 159 complete polls from 63 to 221. All were LIVE and all matched the host renderer through sequence 1,872. The receiver stored every reading on this run. The truncated line for poll 62 was excluded. The five passing recordings cover **512** complete headless polls, plus five additional heartbeat frames. The original WAITING regression remains a separate negative test. Physical panel and touch behavior remain unmeasured.
