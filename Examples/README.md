# XIAO examples

[Combining features](Composition/README.md) · [Connection tests](Connections.md) · [USB bench](Bench/README.md) · [Hardware and wiring](Hardware.md) · [Experiments](Experiments.md) · [Style guide](../Handbook.md)

**Start with a failure you can reproduce.** Try a lost reply from SQLite, a sender restart with an LED on or a slow camera viewer. The [three-port bench](Hardware.md#three-port-bench) has several tested combinations. In the [SCD40 history](AirStation/History/viewer/scd40.html), the round display received all four readings missing from the Pi’s recording.

## Follow a feature through the code

Start with [the ten-minute guide](../STYLE_GUIDE.md). Pick the smallest example with the behavior you need, then follow the change that forces two features to interact.

| Goal | One responsibility | Add a competing need | Check the outcome |
| --- | --- | --- | --- |
| Report a reading | [Read the SCD40](AirStation/main/main.cpp) | [Feed a display, recorder and uploader](Composition/GrowingAnApp.md) | [Compare which IDs arrived](Control/Wifi/Upload/results/delivery.html) |
| Keep history through link loss and reset | [Decide when an offer is durable](../Idf/OfflineStorage.md) | [RAM, files and raw flash](OfflineStorage/Comparison/README.md) | [Reconcile boots with the Pi](OfflineStorage/Delivery/README.md) |
| Change a setting during sampling | [Separate the reply and the applied value](../Cpp/Results.md#separate-the-command-from-the-setting) | [Room Monitor in two browser tabs](RoomMonitor/README.md#run-the-preview) | [Compare the panel, web and stored readings](RoomMonitor/README.md#test-the-failures) |
| Control an LED | [WebSocket client](SocketClient/README.md) or [BLE peripheral](Control/Ble/README.md) | [Share the output and expose HTTP status](ConnectedLight/README.md) | [Change who can take over](Composition/README.md#change-one-requirement) |
| Stream media | [Check each peripheral](SenseCheck/README.md) | [Send camera and audio while capture continues](SenseStream/README.md) | [Stall a receiver](SenseStream/results/diagnostics/README.md) |
| Wait for an event | [Recheck a timer deadline](TimerWake/Deadline/README.md) | [Wake on the Wio's interrupt or a backup timer](LoRa/IrqWake/README.md) | [Compare delivery and signal with an awake listener](LoRa/PacketWake/README.md) |
| Keep a history over LoRa | [Decide whether the last fix is fresh](Gnss/README.md#use-the-result) | [Handle a lost reply](LoRa/Pair/README.md) | [Restart both ends with one reading in flight](LoRa/Delivery/README.md#follow-reading-4) |

## Before adapting a radio example

Decide who may read, control and confirm storage separately. Start with the operation that changes something on the device.

| Operation | What must the caller establish? | Where to look |
| --- | --- | --- |
| Subscribe to a reading | Which enrolled device is asking, and may it see this stream? A name helps a scanner find a candidate. | [The BLE subscriber](AirBle/README.md) practices discovery and reconnection with public readings. |
| Take over an output | Does this session still belong to a controller, and has the previous claim expired? | [The grant exercise](ConnectedLight/Grants/README.md) supplies identities locally and uses the desk sign's real arbitration code. |
| Open a private stream | Which application endpoint is allowed to receive it? On the Ethernet bridge the services live on the hosts beyond the radios. | [Seeed media](HaLow/Media/README.md) and [LILYGO Ethernet](HaLow/Bridge/README.md) exercise transport under bench assumptions. |
| Retire a queued reading | Did the enrolled recorder confirm a commit for this exact queue entry? | Compare a [physical restart with a trusted peer](LoRa/Delivery/README.md#follow-reading-4) with the [authenticated receipt exercise](LoRa/Receipt/README.md) using public fixtures. |

Both permission exercises run offline. Keep the radio examples on a trusted bench. The [design brief](../Research/README.md#dedicated-security-review) records the assumptions and the follow-up checks on devices.

## Ready to run

Run from the workspace root. These commands leave hardware and cloud services alone.

| Example | Command | Evidence |
| --- | --- | --- |
| [USB identity check](Starter/README.md) | `./check.sh starter c6`, `./check.sh starter sense` or `./check.sh starter plus` | [All nine boots](Bench/README.md#device-evidence-14-december-2026) passed identity, heap and command checks. |
| [HTTP and HTTPS reuse](OfflineStorage/Burst/README.md) | `./Examples/OfflineStorage/Burst/check.sh` · `./Examples/AirDisplay/check.sh` | Compare consecutive uploads and [one-second display polls](AirDisplay/README.md#compare-new-and-persistent-connections). Charge retries to the original reading. |
| [Offline storage](OfflineStorage/README.md) | `./Examples/OfflineStorage/check.sh` | [Costs on a 4 MB C6](OfflineStorage/Comparison/README.md) and [Room Monitor with a persistent queue](OfflineStorage/Delivery/README.md). [View twelve hours of measurements](OfflineStorage/Endurance/explore.html). |
| [Room Monitor](RoomMonitor/README.md) | `./Examples/RoomMonitor/check.sh` · `uv run --script Examples/RoomMonitor/Host/check.py` | [Two C6s with SCD40 and round panel, Chromium, HTTPS and SQLite](RoomMonitor/Trial/Bench.md). [S3 BLE and web edits](RoomMonitor/Host/README.md#use-the-ble-console-as-the-other-writer) tested in both orders. [Compare retries, loaded disconnects and BLE during Wi-Fi loss](RoomMonitor/Trial/Retry.md). |
| [AirStation](AirStation/README.md) | `./check.sh air esp32c6` or `./check.sh air esp32s3` | [Four complete batches and a reset](AirStation/README.md#scd40-on-the-replacement-c6) on a C6. The host exercises the driver with simulated I²C. |
| [AirStation history](AirStation/History/README.md) | `python3 Examples/AirStation/History/check.py` | Host SQLite retry test. Run [the physical SCD40 replay](AirStation/History/scd40/README.md) with `python3 -B Examples/AirStation/History/check_paired.py`. |
| [SenseCheck](SenseCheck/README.md) | `./check.sh sense` | Initial checks on two hosts, then [24 repeated runs](Bench/results/sense.txt) on the powered hub. |
| [Sense card diagnostic](SenseCard/README.md) | `./check.sh card` | Built for the 8 MB S3. Host-tested clock reset, card status and cleanup. Slot tests still need hardware. |
| [Sense file timing](SenseCard/File/README.md) | `./check.sh card file` | Separate opt-in writer for a disposable card. Built and host-tested. Physical file timing and refusal remain open. |
| [Retry policy](../ESPStateLab/Async/README.md) | `./ESPStateLab/Async/check.sh` | Explicit state and a coroutine on the C6 and Sense. Tests include cancellation, late completions and failed allocation. |
| [AudioBuffer](AudioBuffer/README.md) | `./Examples/AudioBuffer/check.sh` | Host test of capture during four sender stalls, including loss at the end. |
| [Combining features](Composition/README.md) | `./Examples/Composition/check.sh` · `./check.sh air-ble` | A fresh host caller switches between two command formats. The C6 and S3 compilers check that two BLE service headers can coexist. |
| [C6 build in an empty directory](Composition/GrowingAnApp.md#rebuild-from-just-the-inputs) | With SDK active, `./check.sh wifi coexist` then `./Examples/Composition/check_sensor_build.sh` | Compare the app binary, ELF, bootloader and partition table. A missing board defaults file still allowed the build to link. |
| [Outbound WebSocket](SocketClient/README.md) | `./check.sh socket` | A C6 client and Pi peer. Fragmentation, heartbeat, backoff, repeated sessions and a Wi-Fi loss with the old socket still open. |
| [Verified HTTPS](HttpsSample/README.md) | `./check.sh https "$CA_FILE"` | One C6 and an isolated Pi. Five synthetic samples, a 503, a lost acknowledgement after storage, a large reply and a certificate mismatch. Generate the temporary public CA first. |
| [SCD40 with HTTPS uploads](Control/Wifi/Upload/README.md) | `./check.sh upload "$CA_FILE"` | A bounded worker runs beside the sampler, HTTP server, WebSocket recorder and BLE publisher. Compare delivery against the Pi and two other boards. |
| [Connected light](ConnectedLight/README.md) | `./check.sh light` and `./check.sh ble sense` | HTTP status, WebSocket client and BLE peripheral on one C6. Four 300-write holds, stale owners, a Wi-Fi outage and an S3 restart. |
| [Viewers and controllers](ConnectedLight/Grants/README.md) | `./Examples/ConnectedLight/Grants/check.sh` | Host policy with supplied identities. Swap BLE and WebSocket roles, revoke both links and retire delayed callbacks. |
| [Desk sign and timing trials](ConnectedLight/Bench/README.md) | `./check.sh light sign` or `./check.sh light timing` with `./check.sh ble bench` | First writer wins for 500 ms. Compare local takeover, a live Wi-Fi drop, a scheduled host reset and active disconnect. Use the timing image only on the bench. |
| [Sensor recovery](Control/Wifi/Recovery/README.md) | `./check.sh wifi coexist-faults` or [`coexist-nack`](Control/Wifi/Recovery/Nack.md) | Two controlled failures, a lost acknowledgement and the [recovered history](Control/Wifi/Recovery/Run2/history.html). Separate tests use real I²C transfers. |
| [Control](Control/README.md) | `./Examples/Control/check.sh` | Host test of command expiry, ordering, reconnects and explicit zero. No motor output. |
| [WebSocket control and history](Control/Wifi/README.md) | `./check.sh wifi`, `./check.sh wifi plus` or `./check.sh wifi sensor` | C6 and Plus LED readback, expiry and receiver retries. [Six versus sixteen history slots](Control/Wifi/README.md#sizing-the-history-queue). [Four active connection failures](Control/Wifi/Flow/README.md) during real SCD40 batches. |
| [HTTP, WebSockets and BLE together](Control/Wifi/Coexist/README.md) | `./check.sh wifi coexist` | [94 readings](Control/Wifi/Coexist/delivery.html) from one SCD40. The panel observed all 94, BLE received 93 and SQLite stored 90. |
| [BLE sensor](AirBle/README.md) | `./check.sh air-ble` | C6 SCD40 publisher and 8 MB Sense subscriber. Two 13-connection runs plus two C6 resets, freshness and resubscription. |
| [BLE control](Control/Ble/README.md) | `./check.sh ble esp32c6` with `./check.sh ble sense` or `./check.sh ble esp32s3` | Two S3 profiles, a 300-command hold on Sense, orderly disconnect and abrupt restart with the LED active. |
| [History viewer](AirStation/History/viewer/README.md) | `python3 -B Examples/AirStation/History/viewer/test_report.py` | Standalone HTML from the Pi database. [Inspect the 45 missing IDs](AirStation/History/viewer/recovery.html). |
| [Preview under load](Preview/README.md) | `./check.sh preview` · `./Examples/Preview/host.sh` | Two camera viewers, an HTTP status server and a BLE subscriber on one Sense. Watch a healthy viewer while another stops reading. |
| [Sense streaming](SenseStream/README.md) | `./check.sh stream` or `./check.sh stream loopback` | [Wireless TCP and WebSocket tests](SenseStream/results/README.md) with verified color bars and synthetic tones. |
| [Binary UART over HaLow](HaLow/Uart/README.md) | `./Examples/HaLow/Uart/check.sh` | Two LILYGO S3s checked peer replies, rejected a stale frame and retried the final message. [Ten of eleven initial batches completed](HaLow/Uart/results/README.md). Three later batches stopped early. |
| [LILYGO Ethernet bridge](HaLow/Bridge/README.md) | `./Examples/HaLow/Bridge/check.sh` | The [physical radios](HaLow/Bridge/results/physical/README.md) matched 400 UDP requests and transferred 5 MiB. A live TCP session survived a brief outage. Three longer outages hit the deadline. |
| [File transfer after an outage](HaLow/Bridge/Resume/README.md) | `./Examples/HaLow/Bridge/Resume/check.sh` | Linux C++26 peers verified a 4 MiB upload despite lost replies and a real radio interruption. |
| [XIAO camera and audio over HaLow](HaLow/Media/README.md) | `./Examples/HaLow/Media/check.sh` | Sense to Plus. Compare TCP delivery, UDP loss and the [sound of missed deadlines](HaLow/Media/results/playout.mp4) with the same camera and generated tone. |
| [Playable HaLow video and audio](HaLow/Bridge/Media/README.md) | `./Examples/HaLow/Bridge/Media/check.sh` | A timed 12-second H.264/AAC program over the LILYGO pair. Compare [clean playback](HaLow/Bridge/Media/results/halow.mp4) with [overload](HaLow/Bridge/Media/results/overload.mp4). |
| [Audio deadlines](HaLow/Bridge/Audio/README.md) | `./Examples/HaLow/Bridge/Audio/check.sh` | Paused receiver, startup outage and 11.52 s live gap with generated PCM. |
| [Video beside commands and audio](HaLow/Bridge/Video/README.md) | `./Examples/HaLow/Bridge/Video/check.sh` | Two passes over a physical link using Linux endpoints and synthetic frame sizes. |
| [GNSS freshness](Gnss/README.md) | `./Examples/Gnss/check.sh` | The L76K on a 16 MB S3 Plus reported 99 fixes in 100 seconds. Four parser pauses and [two unforced timeouts](Gnss/README.md#when-a-longer-live-run-failed) tested expiry and recovery. |
| [GNSS backlog](Gnss/Backlog/README.md) | `./Examples/Gnss/Backlog/check.sh` | The Plus stopped reading for five seconds. Both buffers held stale data. Only one reported overflow. |
| [Timer wake](TimerWake/README.md) | `./Examples/TimerWake/check.sh` | S3, Plus and C6 in two orders. Compare the S3 IRAM option, reject a damaged checkpoint and check [the same deadline policy on the host and S3](TimerWake/Deadline/README.md). |
| [Energy per delivery](Power/README.md) | `./Examples/Power/check.sh` | Replay 80 ordinary PowerBread sessions, [120 interruptions](Power/README.md#what-if-the-recorder-closes-without-stop) and two no-load traces. Check gaps and zero deliveries on synthetic data. |
| [Wio sleep](LoRa/Sleep/README.md) | `./Examples/LoRa/Sleep/check.sh` | 72 warm and cold wakes. Check BUSY and the modem after waking. |
| [Wake from DIO1](LoRa/IrqWake/README.md) | `./Examples/LoRa/IrqWake/check.sh` | 48 observations across two boards, including the masked interrupt route and a pending event. |
| [Sleep between packets](LoRa/PacketWake/README.md) | `./Examples/LoRa/PacketWake/check.sh` | A C6 sender and an S3 listener. Check each wake against the message, reply and eventual receive timeout. |
| [LoRa module check](LoRa/README.md) | `./Examples/LoRa/check.sh` | The 8 MB S3 kit and 4 MB C6 header radio each passed five standby and packet-type checks. This probe never transmits. |
| [LoRa point-to-point](LoRa/Pair/README.md) | `./Examples/LoRa/Pair/check.sh` | S3 kit and C6 header in both directions. Lost final ACK, wrong run ID, receiver reset and fresh batch. |
| [GNSS status over LoRa](LoRa/Delivery/README.md) | `./Examples/LoRa/Delivery/check.sh` | One Plus status capture, two Wio endpoints. Resume after either or both boards restart. Six retries left the saved totals unchanged across eight runs. [A ninth batch](LoRa/Delivery/README.md#did-zero-readings-arrive) delivered eight unavailable observations. |
| [Authenticated receipt exercise](LoRa/Receipt/README.md) | `./Examples/LoRa/Receipt/check.sh` | Offline with OpenSSL 3+. Lose every first reply, change owners and reconcile uncertain saves. Public fixtures and simulated storage. |
| [Persistent delivery](HaLow/Delivery/README.md) | `./Examples/HaLow/Delivery/check.sh` | Two S3s retained a queue and a running total through lost replies and restarts. [Investigate interrupted NVS writes](HaLow/Delivery/NvsTest/README.md). |
| [HaLow transport](HaLow/README.md) | `./Examples/HaLow/check.sh` | Two MM6108s exchanged UDP and TCP under `US` and recovered after AP resets. The board file lacks `CA`. |
| [Local link](LocalLink/README.md) | `./check.sh link` | C6 supplies a private Wi-Fi link for the Pi and the Sense. |
| [Round air display](AirDisplay/README.md) | `./check.sh display touch`, `demo`, `panel` or `panel-fixture` | [Pixel preview](AirDisplay/preview.png), headless checks and [150 SPI polls](AirDisplay/README.md#round-screen-on-the-deck) on a C6 with the round board fitted. |

`./check.sh` includes portable tests and hardware log replay. Firmware builds need the [active SDK](../README.md#run-the-checks) and may download pinned drivers on first build. No command auto-selects a port. Each experiment starts independently.

## Reference checks on 14–15 December 2026

Apple Clang 21 passed the two C++26 host checks. The GNU C23 host test compiled `jef-sure/scd4x` 0.3.0 against a simulated bus, handled a pending conversion and rejected each corrupted word. The valid fixture yielded 500 ppm, 25.003 °C and 37.002% RH. These values came from a published test vector.

AirStation linked with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off. The application binaries measured **143,648 bytes for C6** and **156,560 bytes for S3**. Both use a 4 MB flash configuration and the default 160 MHz clock. The separate [Plus reference](../Research/Performance.md#timed-on-s3) runs at 240 MHz. The [bare C6 test](Bench/results/round08/air.txt) passed its missing-sensor check. A [replacement C6](AirStation/results-scd40.txt) read the SCD40 on D4 and D5 with the same firmware.

[SenseCheck](SenseCheck/README.md#physical-check-on-14-december-2026) returned all 48 camera buffers and measured 64,000 microphone samples **per host** across four runs on each. The tests ran sequentially over USB with Wi-Fi off.

Four host suites in the [badge ESP code](https://github.com/meech-ward/esp32-badge-video-streamer/tree/9b7a450d080a47dc8a52c983f029efcf98aca4ae/esp) passed with Apple Clang 21, C++20 and address and undefined behavior sanitizers. They exercised stream timing and status (17 checks), white balance (430), camera clocks (96) and banding (2,529). The protocol suite needs code outside the ESP directory and was excluded. [Both HaLow roles](Hardware.md#radio-decision) linked with a patched component. The [Sense stream](SenseStream/results/README.md) has since run on physical hardware. [Canadian startup](HaLow/README.md#why-startup-stopped) reached the same board file error on both S3s.

## Test sequence

Our reference bench used a Mac for builds, a Linux USB host for serial logs and flashing, and a Raspberry Pi for test Wi-Fi and local clients. This keeps the USB console available when the application loses its network connection. Test a receiver failure separately from a Wi-Fi failure.

| Order | Hardware | Product question | Observable result |
| --- | --- | --- | --- |
| 1 · tested | Bare C6 + Pi | Can we repeat a test after a reset or reconnect? | Verify board identity and build, check for a missing sensor, then use WebSocket commands to drive the onboard LED. Time expiry and reject stale commands after reconnect. |
| 2 · tested | C6 + Pi | Can a reading survive an outage and a lost acknowledgement? | Generate numbered samples. Stop the receiver, restart it, lose a reply after saving and retry. Reconcile every ID with SQLite or an explicit gap. |
| 3 · tested | Standard S3 Sense + Pi | Can the camera and microphone tolerate a slow receiver? | [WebSocket and credit-based TCP previews](Experiments.md#what-keeps-a-preview-fresh), JPEG age, returned buffers, audio gaps and memory. Use test material for media transfers. |
| 4 · tested | C6 + SCD40 | Is a reading fresh, pending, missing or invalid? | Six fresh measurements and clean shutdown. Replace generated samples in the history test with the real sensor. |
| 5 · SPI and headless checks passed | Second C6 + round display | How should live state age when the source disappears? | [All 28 sequences observed](AirStation/History/scd40/README.md). Old readings show their age. [Five taps, hold, slide and RGB order passed](AirDisplay/README.md#guided-touch-and-color-check). |
| 6 · US link tested | Two XIAOs with one Seeed HaLow module each | Can the [AP and station](Hardware.md#radio-decision) exchange data and recover after a restart? | [Two S3s over HaLow](HaLow/Link/README.md) matched 240 UDP requests in the final steady run, transferred 5 MiB across 20 TCP connections and recovered after an AP reset during each protocol. [Six delivery runs](HaLow/Delivery/README.md#six-runs-on-the-seeed-pair) each accounted for all 16 readings. |
| 6b · serial link tested | Two LILYGO T-Halow VER1 boards | When can we safely repeat a binary request? | [The receiver must remember the previous result](HaLow/Uart/results/README.md#how-a-successful-fault-test-hid-a-bug). A local write error stopped the session. A fresh session succeeded. |
| 7 · tested | S3 Plus with L76K, S3 kit, C6 with Wio | Which observations should the caller trust? | [Expire old fixes](Gnss/README.md#when-a-longer-live-run-failed) and [distinguish unconfirmed work from an ignored request](LoRa/Pair/README.md#two-radios-on-the-bench). |
| 7b · tested | Same three boards | What must survive a restart? | [Transfer eight status observations](LoRa/Delivery/README.md#follow-reading-4) via the USB host and raw LoRa. Preserve one queued copy until a matching receipt. Commit the receiver’s effect and ID together. |
| 7c · tested | Same three boards | What still works when an owner pauses? | [Age a UART backlog](Gnss/Backlog/README.md), [time light and deep sleep](TimerWake/README.md) and [keep listening for packets](LoRa/PacketWake/README.md). |
| 8 · pending | Battery target and external power meter | What does one delivered reading cost? | Compare energy, peaks and recovery with USB debugging disconnected. |

**[Combined demo](AirStation/History/scd40/README.md)** — A C6 publishes CO₂, temperature and humidity. A second C6 polls for the latest reading and draws it on the round screen. The Pi records the history. Interrupt recording and compare the sender’s drop count, the display trace and the rows in SQLite. Keep [Supabase](Experiments.md#later-authenticated-history) for a later experiment.

## What each example should leave behind

- A small runnable client, its wiring or setup, and a command to reproduce a success and a failure.
- A hardware test that identifies the board independently of its current port. Keep flashing separate from checks that a reader can run offline.
- A report with build identity, flash and RAM cost, observed timing and what happened under load. Distinguish local acceptance, output applied and data stored.
- A firmware identity in each new device log. Replay every capture the report cites. Check that a reset halfway through or an inconsistent row fails the replay.
- A recommendation for the next project. Update the guide when the evidence generalizes. Keep an example self-contained until a second real caller needs the same behavior.

## How an example changes the guide

1. Write the client and one failure case. State the decision the test could reverse.
2. Try the current SDK or a maintained component. Keep device policy in the example. Extract shared code only after a second caller shows which parts actually repeat.
3. Record the SDK, component versions, board, build flags, test input and result. Label each result as host, simulated driver, linked firmware or physical device.
4. Test the same claim under pressure. Report missed work, timing and memory as well as the happy path. A local finish, a successful send and a committed row mean different things.
5. Change the narrowest relevant section of the [portable guide](../STYLE_GUIDE.md) or [SDK companion](../ESP_IDF.md). Link the case that justifies it. Keep findings specific to one sensor or one binary with the example.

When a second opinion would help, prepare a short brief naming the review type, open question, relevant files and checks. For an API comparison, two reviewers can work from the same client requirements and guide. One can implement a minimal SDK solution and the other an independent caller with failure tests. Swap their tests and compare observable behavior, dependencies, flash, RAM and clarity.
