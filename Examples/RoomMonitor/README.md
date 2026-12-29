# Room Monitor

**Try the room monitor on a laptop, then run the same decisions on a C6.** The SCD40 produces a measurement. A browser shows the trend. Someone changes the warning limit over BLE while the browser is editing it. The archive stops answering. Which value applies, which readings survive and how does each person find out?

[Device results](Trial/Bench.md) · [Keep history offline](../OfflineStorage/Delivery/README.md) · [Retries and station loss](Trial/Retry.md) · [Run the preview](#run-the-preview) · [Trace an edit](#trace-an-edit) · [Test the failures](#test-the-failures) · [Prepare the boards](#prepare-the-boards) · [Capture a boot](#capture-a-complete-boot) · [Build results](#build-results)

**Tested on two C6s and an S3 with the real SCD40, round panel, BLE, two Chromium views and Pi HTTPS archive.** [The equipment trial](Trial/Bench.md) distinguishes ten stored but unconfirmed readings from six refused by a full queue. The [live edit comparison](Trial/Bench.md#which-writer-wins) shows each writer rejecting a stale edit from the other side and a saved BLE setting surviving a reset. The [host test](Tests/check.cpp) forces overlap between writers. It uses a trusted, isolated bench. Anyone who can reach the local web or BLE controls can change the threshold. The HTTPS client checks the receiver's certificate. The receiver has no client authentication. Use synthetic or non-private readings and keep the services off public networks. See the [radio design guidance](../../Idf/Security.md) before relying on peer identity.

![Room Monitor dashboard running in Chromium with synthetic data](results/dashboard.png)

[Mobile view](results/mobile.png) · [Lost save reply](results/stale.png) · [Browser run](results/browser.txt) · [Integration run](results/integration.txt) · [Adapter checks](results/host.txt)

## Run the preview

From the repository root, use a C++26 compiler, Python 3.11+, uv and OpenSSL 3. Set `OPENSSL` to its executable if necessary. The first uv invocation can download dependencies.

```sh
uv run --script Examples/RoomMonitor/Host/demo.py --port 0
```

Open the local address printed in the terminal. Two tabs make a good test. Start editing in the first tab. Save 400 in the other. The first draft stays visible but loses the right to overwrite the new value. Select **Use current**. The next two five-second conversions should take the warning from **Awaiting sample** to **One high reading** to **Warning active**. Try **Set to off** and then **Save limit**.

The [preview](Host/demo.py) binds only to loopback. The command above selects a free port. Omit `--port` to use 8080 if available. Ctrl-C ends it and removes its temporary files. The [C++ child](Host/device.cpp) uses the firmware service, parser and encoders. Memory stands in for NVS. Python generates measurements, handles HTTP and WebSockets and forwards jobs to the actual [HTTPS receiver and SQLite database](Archive/README.md). The simulated page adds a label and suppresses MCU memory numbers. Firmware transport and flash tests run separately.

The [two-writer exercise](Host/README.md) checks conflicts, warning transitions and the final numeric limit. The [browser restart test](Browser/README.md#keep-two-drafts-across-a-restart) checks the same interface with real UI controls and saved drafts. Both persist changes on a physical monitor. The [USB replay](Trial/README.md#replay-the-recorded-bench-runs) needs no hardware.

### Compare three readers

After the first sample, run the following in a second terminal. Substitute the port printed by the preview. The [read-only observer](Host/observe.py) brackets the panel request with an HTTP status read and a WebSocket read. A conversion between calls is allowed. If the sequence matches, the measurements and acquisition time must agree, including between polls. An unrelated edit can advance the settings revision. During a stable interval it requires at least two distinct panel readings. Use the monitor's IPv4 address and omit the port for the physical test later.

```sh
uv run --script Examples/RoomMonitor/Host/observe.py 127.0.0.1 --port 8080
```

In the [preview run](results/observer.txt), all 15 comparisons agreed across four panel identities. The number of conversions depends on when polling starts. The host reports zero for unmeasured heap counters.

## Trace an edit

Follow three numbers through this app.

| Identity | Advances when | Used by |
| --- | --- | --- |
| Boot | A new producer starts with a new 64-bit token | Every client. Reconnects can see sequence one again |
| Sequence | The sampler records one successful conversion, even if its ppm is unchanged | Latest reading, trend, panel and archive |
| Revision | A save succeeds or might have changed storage | Both writers. Ordinary measurements never invalidate a draft |

1. [The sampler](main/main.cpp) alone runs the [SCD4x driver](../Control/Wifi/main/sample.cpp). It assigns a sequence before handing a copy to the bounded history queue. A fault retains the last good value and breaks the warning streak. The next batch retries pending cleanup before reacquiring the sensor.
2. [The service](main/service.hpp) owns one snapshot. Copy it under a short lock, then format or send it after unlocking. The browser requests the latest state once per second. The [round panel](../AirDisplay/README.md) polls independently. Neither needs to replay every reading. The archive needs the original identities, acquisition times and explicit loss counts.
3. [The browser](main/index.html) remembers boot and revision at the first edit. The [S3 console](Central/README.md) remembers them on an explicit `READ`. Both send the observed version with one requested limit. A writer already in flash makes a competing request busy. An outdated version conflicts. Never automatically repeat a write whose reply was lost.
4. [Settings](main/settings.cpp) owns a private NVS partition. A confirmed missing key gives a 1,000 ppm default. Zero disables the warning. Enabled limits are 400–5,000 ppm. A read failure leaves the limit unknown. A failure before the setter keeps the previous revision. A failed setter or commit leaves the applied value unchanged and persistence uncertain, and advances the revision. A later rejection cannot clear that uncertainty. A valid explicit save can recover even if the requested value is already in use.
5. The writer releases the state lock during NVS I/O. It applies the result to the **current** state. A conversion or a fault arriving during the save must survive. A confirmed change to a different enabled limit starts counting from the next conversion. Reapplying the same limit preserves the count.

The [warning logic](main/model.hpp) requires two consecutive fresh readings at or above the limit. A low reading clears it. At 12 seconds the reading becomes stale. A gap that long also breaks the streak. Refreshing, reconnecting and receiving two copies of one observation never advance it. The monitor computes both `awaiting` and `stale` for BLE and the web view. The browser also ages the last reply locally while it waits.

### Interfaces

| Caller | Request | Reply |
| --- | --- | --- |
| Browser | HTTP `GET /` | Embedded page with no external assets |
| Diagnostic client | HTTP `GET /api` | One JSON snapshot, including edit, queue, internal heap and HTTP stack observations |
| Round display | HTTP `GET /latest` | One [panel report](../AirDisplay/main/reading.hpp), including any current sensor error |
| Dashboard | WebSocket `/ws` with one complete text frame `GET` or `SET <16-hex-boot> <revision> <ppm>` | A snapshot with this request's `result` and the latest ordered edit `latest` |
| Sense | [RoomAir](Central/README.md#the-wire-contract) | A 20-byte read and a 14-byte write with response, both within the minimum ATT MTU |
| Uploader | [HTTPS PUT](Archive/README.md#receipt-and-retry-rules) with boot, sequence and conversion | Matching receipt after commit. One retry for a transient failure |

A successful edit can be overtaken before its reply snapshot is copied. Display the request outcome and the current setting separately. A busy request never entered the ordered stream. Malformed messages rejected by a transport never reached the service. The revision check prevents stale edits. It supplies no authorization.

## Test the failures

Run these from the repository root. The C++ checks need no SDK. The observer and archive tests use Python. The receiver also needs SQLite and OpenSSL 3. The browser tests use a fresh headless profile.

```sh
./Examples/RoomMonitor/check.sh
SANITIZE=1 ./Examples/RoomMonitor/check.sh
uv run --no-project --with playwright==1.66.1 -- playwright install chromium --only-shell
uv run --script Examples/RoomMonitor/Host/check.py
uv run --script Examples/RoomMonitor/Browser/check.py
uv run --script Examples/RoomMonitor/Host/test_exercise.py
uv run --script Examples/RoomMonitor/Host/test_compete.py
uv run --script Examples/RoomMonitor/Browser/test_restart.py
```

| What failed deliberately | What the test requires |
| --- | --- |
| [Flash pauses during a web edit](Tests/check.cpp) | Another writer gets busy. Reads continue. A conversion and sensor fault survive completion |
| [The BLE host task cannot start](BleTest/peripheral.cpp) | Return the error to startup. A second caller cannot replace the service behind registered callbacks |
| [A BLE reply disappears](BleTest/check.cpp) | The S3 discards its one-use version. A fresh read can show the successful edit |
| [Sending a WebSocket reply fails after one payload byte](WebTest/check.cpp) | The write already succeeded. Repeating that revision conflicts |
| [The browser loses a save reply or receives silence](Browser/README.md) | No automatic resubmission. Retire the old socket and wait for a valid snapshot |
| [A duplicate reading changes its measurement or acquisition time](Host/test_observe.py) | Reject it even if both replies within the current poll agree |
| [The uploader reboots with an unconfirmed reading](DurableTest/README.md) | Keep the original boot, sequence and body until the matching receipt releases the head |
| [The HTTPS receiver commits and then disconnects](Archive/README.md) | A repeat confirms the same row. A changed body under that key conflicts |
| [A real browser and the recorder run together](Host/check.py) | The panel still receives sample 6 while the simulated worker holds one job and four wait. The receiver stores 1 through 5, then 7 and the next boot's 1 |

The [NVS emulator](NvsTest/README.md) runs separately with the SDK active. In 522 limited-write trials and two malformed-setting trials it reopened the flash image in a fresh process. **The same flash error restored either 1,200 or 900 ppm.** In all 231 trials with a final unrestricted save of 1,200, the next process restored 1,200. These are emulator results. The fixture leaves the shared NVS bytes untouched.

```sh
# Activate your ESP-IDF environment first.
./Examples/RoomMonitor/NvsTest/check.sh
python3 -B Examples/RoomMonitor/Archive/check_sdk.py
```

The [native SDK check](Archive/README.md#run-esp-idf-over-loopback) exercised the actual FreeRTOS uploader and ESP-IDF TLS stack against SQLite on loopback. A certificate mismatch ended the job after one attempt. A locked database caused exactly one retry. With the lock released, a lost reply, duplicate, conflict and maximum-size sample left exactly two rows.

The [combined preview test](Host/check.py) checks all seven SQLite rows. Its restart reconstructs the C++ service with the simulated saved value after an uncertain edit. The independent [firmware worker test](Archive/check.cpp) drives 20 offers through the FreeRTOS and HTTP adapters with scripted SDK results. The browser fixture can create [desktop and mobile captures](Browser/README.md). Use `./check.sh host` for the broader workspace suite, including the C++ portions of this example.

### Run the application entry point

After [building the monitor](#prepare-the-boards) once to fetch the sensor driver, run the following from the workspace root. An absolute `SCD4X_DIR` pointing at another copy of the pinned component also works.

```sh
./Examples/RoomMonitor/AppTest/check.sh
SANITIZE=1 ./Examples/RoomMonitor/AppTest/check.sh
```

[Seven separate starts](AppTest/check.cpp) enter the actual [app_main](main/main.cpp). Five exercise failed station setup, missing sampler memory, BLE failure, a failed join and unavailable history. The sixth reaches two conversions before clock setup and Wi-Fi provisioning. The last one runs the real C sensor driver, sampler, service, panel parser and display decision on a [simulated bus](../Control/Wifi/SamplerTest/README.md). The scheduler, clock, flash, transport startup and archive offers are scripted. The [trace](results/app.txt) shows virtual time. Its zero watermarks and test digest are placeholders.

| Conversion | What happened at 500 ppm |
| --- | --- |
| 1 | The monitor applied 400 ppm. A 450 ppm edit won before the log line was printed. Reading 1 still names revision 1 and limit 400. There was no archive destination. |
| 2 and 3 | Under revision 2 the first high reading was pending and the second activated the warning. The panel saw both even though the queue refused 3. |
| No new reading | A read and two attempts to stop the driver failed. The panel retained 3 with `SENSOR`. The sampler finished cleanup before acquiring a new bus. |
| 4 and 5 | The warning counted from one again. A later conversion timeout left reading 5 visible with a fault. |

Both runs produced the same trace. The [USB capture test](Host/test_capture.py) replays its sample rows through a simulated serial port. The [archive check](Archive/test_reconcile.py) uses the trace’s firmware-encoded JSON with scripted delivery counters. A scratch change to re-read the revision after offering the reading mislabelled conversion 1. The check failed even though the sensor recovered.

### What the host run changed

- **Let the producer decide when a new rule takes effect.** At first the browser worked out that a high reading predated a new limit. The S3 could still print normal. Both now consume the same explicit `awaiting` decision. Both can see `stale` at 12 seconds. The browser still needs its own clock when replies go quiet.
- **Use a different version for edits and readings.** A busy sensor should never invalidate an untouched setting. A possibly successful flash write must invalidate an old draft. [The handbook example](../../Cpp/Delivery.md#which-changes-invalidate-an-edit) uses the overlap test to explain why.
- **Let the application decide whether BLE is essential.** On ESP-IDF 6.1.1 the convenience function for starting the NimBLE host aborts on task creation failure. [The peripheral](main/ble.cpp) calls the checked function once and [startup](main/main.cpp) can still proceed to Wi-Fi. This handles a host task failure. It does not release every resource from partial initialization or promise that Wi-Fi will have enough memory.
- **Keep the short-write adapter specific to WebSockets.** ESP-IDF 6.1.1's HTTP send loop already handles partial writes. Installing the override after the WebSocket upgrade lets the large page use normal HTTP handling. The [handler test](WebTest/check.cpp) forces a partial reply after a successful edit.
- **Treat queue pressure and receiver state separately.** In the [paired trials](Trial/Retry.md) skipping retries under load let the Pi store five more readings when replies arrived late, but lost four readings when the first request was refused. Keep the single retry here. Applications that need complete history should retain unconfirmed work across network changes.
- **Keep one service and two small writers for now.** The [mixed trial](Trial/Bench.md#which-writer-wins) measured at most 12.784 ms in a successful BLE save callback. Keep the synchronous path for occasional edits on this bench. For a tighter latency requirement, measure under the intended load before paying for another task, queue and completion message.

The host C++ builds passed at `-O2` and with address and undefined behavior sanitizers. In scratch copies the tests failed when the revision comparison was removed, when an uncertain save kept the old revision and when two high readings 12 seconds apart counted as consecutive. The [host log](results/host.txt) includes simulated transport and timer values. Zero timing or heap values there have no device meaning.

## Keep readings across reset

The default preview and firmware use a best-effort RAM queue. Choose [the durable build](../OfflineStorage/Delivery/README.md) when losing an unconfirmed reading matters. It changes the partition table and upload policy. An accepted offer is still in RAM until `STORE saved`. Open **Device details** on the dashboard to check the recorder independently of the live reading. HTTP `/api` and the WebSocket include its [status and loss counters](../OfflineStorage/Delivery/README.md#diagnose-a-stopped-recorder). The 20-byte BLE read and the round display still report local state. Neither proves that history reached the Pi.

### Choose a failure to reproduce

| Symptom | Check first | Worked experiment |
| --- | --- | --- |
| The history has readings the panel skipped | Compare the retained identity with the next live one. Check both against the Pi | [9,112 stored, 8,855 shown live in twelve hours](../OfflineStorage/Endurance/README.md#twelve-hours-on-the-bench) |
| The display updates during a gap in history | Compare each local sequence with accepted, saved, released and recorded identities | [3,969 pending and 734 new conversions](../OfflineStorage/Backlog/README.md) |
| The receiver has recovered but the monitor is waiting | Check the clock, link generation and scheduled retry | [Clock and receiver repair](../OfflineStorage/Repair/README.md) |
| The server was replaced and the queue refuses work | Preserve the queue with its original destination before any erase | [Stopped outbox](../OfflineStorage/Snapshot/README.md#what-a-receiver-change-looked-like) |
| BLE replies sometimes slow down near an erase | Time the callback separately from the round trip | [Paired observations](../OfflineStorage/Rotation/README.md) |
| A connection stays open but answers are slow | Compare new and carried requests with the same workload | [Panel GET](../AirDisplay/README.md#compare-new-and-persistent-connections) and [upload burst](../OfflineStorage/Burst/README.md) |

## Prepare the boards

Keep these three roles on the hub for the whole trial. Identify each board by carrier, flash size and USB identity. The two C6s have different images. All commands here build or test locally. Use the [bench procedure](../Bench/README.md) separately for deployment.

| Role | Board | Input or output |
| --- | --- | --- |
| Monitor | 4 MB XIAO C6 with the [SCD40 breakout](../AirStation/README.md#bench-setup) | D4 SDA, D5 SCL. Private settings partition `room_cfg` |
| Display | Second 4 MB XIAO C6 with the [round touch panel](../AirDisplay/README.md#prepare-two-boards) | Use `panel` normally or `panel-trace` for paired USB checks. No SD card or coin cell required |
| BLE console | 8 MB XIAO S3 with 2.4 GHz antenna | USB commands. The `sense` profile also fits the tested 8 MB kit host. Camera and microphone unused |

For a compile-only check, generate a temporary identity in a **new** directory. For deployment, [create the receiver's identity on the Pi](Archive/README.md#bring-up-the-private-pi-receiver) and build the monitor with its public CA instead. Never copy its server key into firmware.

```sh
# Activate your ESP-IDF environment first.
mkdir -p work/room-build
python3 -B Examples/RoomMonitor/Archive/identity.py work/room-build/compile-only
./Examples/RoomMonitor/build.sh work/room-build/compile-only/ca.pem
./Examples/AirDisplay/build.sh panel
./Examples/RoomMonitor/Central/build.sh
python -B Examples/RoomMonitor/images.py work/room-build/compile-only/ca.pem
SCD4X_DIR="$PWD/Examples/RoomMonitor/managed_components/jef-sure__scd4x" ./Examples/Control/Wifi/SamplerTest/check.sh
```

The [image check](images.py) uses the bench runner without SSH. It verifies the chip and flash headers, application name, ELF identity and partition fit for all three images. For the monitor it checks the private settings partition, exact CA and embedded dashboard. Select the Pi's CA for this check and for the runner's `--ca` on flash and join. The C6 chip and flash checks alone cannot distinguish the two carriers.

For the [recorded display comparisons](Trial/Bench.md#when-did-the-display-lose-contact), substitute `panel-trace` or `panel-timing` for `panel` and add `--panel-trace` or `--panel-timing` respectively to the image check. The two diagnostic profiles have separate build directories.

For [the retry and outage trials](Trial/Retry.md), append `retry-always`, `retry-empty` or `outage` to the monitor build command. Use `--monitor` with that profile in the image check. The default build keeps one retry on transport or busy errors and the ordinary station reconnect delay.

### First device run

1. Start the monitor with no USB provisioning. Record the boot token, ELF digest and `ROOM` rows. The sampler and BLE start before waiting for the clock or the first lease. On the Sense use `ID`, `CONNECT`, `READ`, `SET 400`, `READ`, one command at a time. Verify a restart restores the setting before Wi-Fi. A shared station initialization error can prevent BLE startup. Inspect `station=` separately.
2. At `TIME READY`, supply `CLOCK <current Unix seconds>` over USB. At `WIFI READY`, use the private [bench join](../Bench/README.md). At `ROOM HTTP status=0` open the monitor's address on the isolated network. Send `SOURCE <Pi IPv4>` to the **monitor**. Join the **panel** and send it `SOURCE <monitor IPv4>`. Settings persist. Clock, network provisioning and destinations must be supplied after reset.
3. Check 60 conversions with two web views, the panel and BLE reads. Save from the browser after an S3 `READ`. A competing `SET` should return ATT 129. Try the reverse. Check zero, a changed threshold, two high readings, and a rejection. Compare the HTTP and BLE service times with the Sense round trip. Collect the minimum internal heap and task stack watermarks while TLS is active.
4. Repeat with the [receiver losing a receipt](Archive/README.md#bring-up-the-private-pi-receiver), then with it stopped, then with a Wi-Fi `DROP` on the monitor. Check BLE and sampling during the outage. The dashboard must retire its socket and the display must mark the reading historical. Resume and [compare the USB log, idle snapshot and SQLite rows](Archive/README.md#account-for-one-boot). A failed job can have committed. A sensor outage produces no job.
5. Restart the monitor while both clients have drafts. Check that the old reading and trend clear, a new boot can start at one, and an old edit cannot overwrite it. Exercise a missing sensor and recovery separately. Keep the raw logs and record any gaps, unexpected resets, timing outliers and memory minima.

### Capture a complete boot

Use the manual steps above for the pre-Wi-Fi test. For the continuous trial, use the dedicated [bench action](../Bench/bench.py) instead. Opening a separate console for each command can lose early readings. The regular `join` command filters application output while it provisions Wi-Fi.

**This resets the selected device.** Confirm the physical C6 and the installed Room Monitor image first. Check the USB host clock and bring up the [isolated Pi receiver](Archive/README.md#bring-up-the-private-pi-receiver). From the workspace root, select the same build and public CA used for flashing. Keep the capture private.

```sh
set -o pipefail
capture=$(mktemp)
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$MONITOR_ID" \
    room Examples/RoomMonitor/.build/esp32c6 --reset --ca "$CA_FILE" \
    --receiver "$PI_IP" --ssid "$TEST_SSID" --seconds 360 \
    < "$PRIVATE_PASSPHRASE_FILE" | tee "$capture"
```

The runner checks the local image and certificate before SSH. It opens USB before reset, checks the monitor's boot digest before setting the clock and checks the running firmware again at the Wi-Fi prompt. After HTTP startup it selects the archive address. Only recognized status and measurement rows are forwarded. The clock, join and source commands are omitted. An unexpected second boot ends the run with an error. The [durable trial](../OfflineStorage/Delivery/README.md) explicitly requests a second boot and checks a fresh boot identity.

Use the printed `WIFI ip=` address to start the [observer](#compare-three-readers), dashboard and panel. While USB capture continues, save an idle `/api` snapshot from the test network and allow the corresponding worker result to print. [Compare the capture with SQLite](Archive/README.md#account-for-one-boot) using the deployed ELF digest. Finishing a timed capture alone proves neither sensor progress nor delivery.

To interrupt a busy uploader, use `--slow-start` on the receiver and `--drop-after 1 --require-backlog` on the runner. The runner checks outstanding jobs when the disconnect actually appears in the log. [Reconcile the retired jobs](Trial/Retry.md) before drawing conclusions about storage.

For the Wi-Fi interruption trial, add `--drop-after 10` to the command before the input redirect. It sends one `DROP` after ten confirmed uploads. A successful run requires the drop confirmation, a disconnect, another lease and an ACK after that lease. Check whether sampling continues while offline. The [USB tests](Host/test_capture.py) and [runner tests](../Bench/test_bench.py) used fake serial traffic, including split lines, repeated prompts and missing recovery events. The [paired run](Trial/steady/monitor.txt) confirmed a new lease and receipt 19 after the deliberate disconnect following 18. The USB reader checks this C6’s [ROM reset marker](../Bench/README.md) to ignore buffered prompts.

## Build results

On 21 December 2026 all three profiles linked with ESP-IDF 6.1.1, matched Espressif GCC 15.2.0 (`esp-15.2.0_20251204`), GNU C++26 and GNU C23, size optimization, exceptions and RTTI off. The monitor uses [jef-sure/scd4x 0.3.0](dependencies.lock). The panel uses [espressif/esp_lcd_gc9a01 2.0.4](../AirDisplay/dependencies.lock). NimBLE is bundled in the SDK.

| Application | App bytes | Free in factory slot | Static DIRAM bytes |
| --- | ---: | ---: | ---: |
| C6 monitor | 1,453,440 | 1,692,288 | 166,723 |
| C6 round panel | 1,063,568 | 472,432 | 151,031 |
| S3 Sense console | 410,576 | 638,000 | 81,710 |

[Image digests and sizes](results/images.txt) use the built binary lengths, the actual partition tables and the DIRAM row of `esp_idf_size` from each link map. The dashboard contributed 25,087 source bytes plus its terminator. Compared with the first monitor build at `ad47c11`, the image grew by 1,296 bytes and static DIRAM stayed the same. The page grew by 1,137 bytes. Generating another CA changes the monitor digest. The map does not include dynamically created task stacks, queue allocations, radio buffers or TLS working memory. The web server requests 7,168 stack bytes, the sampler 5,120 and the uploader 8,192.

On 22 December the [ordinary monitor rebuilt with the shared request code](results/ordinary-images.txt) used 1,453,488 app bytes and 166,723 static DIRAM bytes. The [durable build](results/durable-images.txt) used 1,457,984 and 166,779 respectively. Allow another 4,096 bytes of stack for the storage task plus its task control block and queues. Both manifests include the trace build of the panel.

### What does the updated recorder cost?

The [storage review](../../Research/Trials.md#offline-storage) changed the shared dashboard, diagnostics, retry logic and flash startup. On the same 4 MB C6 and SDK, the current monitor profiles have the following linked costs. Each manifest also lists the S3 and the panel build selected at inspection. Compare the **monitor** rows here.

| Monitor build | App bytes | Static DIRAM bytes | GCC frame estimates |
| --- | ---: | ---: | --- |
| [Ordinary RAM queue](results/recorder/ordinary.txt) | 1,455,616 | 166,731 | [Upload task 128 B](results/recorder/ordinary-frames.txt) |
| [Durable](results/recorder/durable.txt) | 1,460,768 | 166,803 | [Upload task 256 B, storage task 192 B](results/recorder/durable-frames.txt) |
| [Durable with append timing](results/recorder/durable-trace.txt) | 1,460,976 | 166,803 | [Upload task 256 B, storage task 208 B](results/recorder/durable-trace-frames.txt) |

Durability adds 5,152 app bytes and 72 static DIRAM bytes over the current ordinary build. Reserve the storage partition and budget the additional worker stack and queues separately. Compared with the earlier durable image, all review changes together added 2,784 app bytes and 24 static DIRAM bytes. The embedded HTML alone grew by 1,812 bytes. Append timing adds 208 app bytes and a serial write on every successful save. Keep that instrumentation in the [timing experiment](../OfflineStorage/Rotation/README.md).

### Choose which stacks to measure

Run `python3 -B Examples/RoomMonitor/frames.py` after building the C6 monitor. It uses the exact compile commands with GCC’s `-fstack-usage` option and separate temporary outputs. [All seven objects](results/frames.txt) matched the build byte for byte after both copies had their debug metadata stripped. Use `--durable` to inspect the [additional storage task and flash ring](results/durable-frames.txt). The report lists up to three of the largest frames per translation unit. The linker can discard unused functions, including the standalone example's `telemetry::put`.

| Function | Own frame in this build | Check on hardware |
| --- | ---: | --- |
| HTTP and WebSocket `answer` | 1,088 bytes | Read `/api` after concurrent saves and full replies. This path holds the 640-byte JSON buffer. |
| Archive worker `run` and shared request `put` | 128 and 448 bytes | Compare `ARCHIVE` stack and internal heap minima during a handshake, timeout and retry. |
| Sampler `publish` | 176 bytes | Check `ROOM` watermarks during faults and a full archive queue. |
| BLE GATT `access` | 144 bytes | Compare edits that reach NVS with conflicts that return early. The edit log measures service time only. |

These are compiler estimates for individual frames, including inlined work. They exclude deeper calls into TLS, NVS, drivers and formatting. Keep the existing task sizes until measuring the actual task low points.

The [device measurements](Trial/Bench.md#what-did-keeping-flash-writes-synchronous-cost) include a full queue and TLS plus web activity. During [the mixed run](Trial/mixed/expected.json), the lowest printed sampler and uploader margins through reading 74 were 4,028 and 4,244 bytes, and the HTTP snapshot reported 4,648 bytes. The [S3 trial](Trial/Bench.md#which-writer-wins) separates BLE callback and GATT round-trip time during the same workload. Both settings adapters block their own callback while writing. The sampler holds no network or flash lock. The single HTTP server shares its thread among readers. The dashboard polls latest state and may skip a brief event. The RAM archive queue can lose pending work on reset.
