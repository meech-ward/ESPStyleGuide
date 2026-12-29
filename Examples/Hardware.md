# What to plug in

[Hardware handbook](../Hardware/README.md) · [Examples](README.md) · [Test cases](Experiments.md)

## First session

**One USB data cable is enough.** Start with a bare XIAO ESP32-C6 for the missing sensor, LED and generated data tests. When ready to take physical readings, identify the SCD4x breakout and its supply, then follow [AirStation](AirStation/README.md#bench-setup) with power disconnected.

**If a second port is available**, connect the standard XIAO ESP32-S3 Sense with its camera and microphone board seated. No microSD, motor driver or external radio is needed for this session. The first media tests use counts and timing only. Use a test pattern and non-sensitive audio for later streaming.

The **XIAO ESP32-S3 Plus** is already the [16 MB reference](../Research/Performance.md#timed-on-s3). It can stay unplugged during C6 work. [Seeed lists](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) 8 MB flash for the standard Sense and 16 MB for the Plus. Both use the `esp32s3` build target. The chip name alone does not choose a board, peripheral layout or flash configuration. Match the physical board, port and measured flash size before any write.

## Three-port bench

The powered hub on the Steam Deck has three ports. Match the individual USB devices to their roles each time the hardware changes. Two identical C6 targets can require different firmware. Keep the Deck awake and reachable over SSH. The Raspberry Pi hosts the 2.4 GHz test network. Use it for the local receiver so that the ESP can reach it without opening a route to the home LAN. Confirm connectivity from an ESP before relying on the link.

| Batch | Keep connected | Tests to prepare together |
| --- | --- | --- |
| First batch · tested | Bare C6, bare 16 MB S3 Plus, 8 MB S3 Sense with camera and microphone fitted and SD slot empty | USB identification and reset, missing sensor, LED control, Wi-Fi and BLE reconnects, generated readings and history retries, Plus performance comparisons, Sense buffer and timing checks |
| Air monitor · tested | Sense, C6 with round display, replacement C6 with SCD40 | Sensor acquisition and reset, display and touch, stale readings, combined BLE and Wi-Fi, outages, replay and history reconciliation |
| Durable monitor · tested | SCD40 C6, round display C6 and 8 MB S3 BLE console with antenna | [Twelve hours](OfflineStorage/Endurance/README.md#twelve-hours-on-the-bench), [full flash](OfflineStorage/Backlog/README.md), [receiver repair](OfflineStorage/Repair/README.md), [USB resets](OfflineStorage/Restart/README.md) and HTTP and HTTPS connection reuse |
| LILYGO · UART and Ethernet tested | Display C6 and two T-Halow VER1 boards with matched antennas | [Serial messages](HaLow/Uart/README.md) can fail even on a connected pair. The [isolated IP bridge](HaLow/Bridge/README.md) carried mixed media, commands and an interrupted upload. |
| LoRa and GNSS · tested | S3 with the kit radio, C6 with the separate Wio radio, second S3 with the L76K | [Five standby checks per radio](LoRa/README.md#wired-probe-results), [ten point-to-point trials](LoRa/Pair/README.md#two-radios-on-the-bench), [L76K expiry and recovery](Gnss/README.md#s3-plus-on-the-bench) and [nine persistent status batches](LoRa/Delivery/README.md#eight-trials). |
| HaLow · US link tested | Display C6, 8 MB standard S3, 16 MB S3 Plus, one Seeed module and antenna per S3 | The [camera and audio experiment](HaLow/Media/README.md) adds the Sense module to the 8 MB station. Both MM6108s passed SPI. [Canadian startup](HaLow/README.md) stopped before pairing. The [US pair](HaLow/Link/README.md) exchanged UDP and TCP and recovered from AP resets. |

### From Room Monitor to Sense storage

Keep both C6s in place with the SCD40 and round panel. Once the recorder has confirmed all pending work, replace just the S3 BLE console with the **standard 8 MB XIAO ESP32-S3 Sense**, expansion board seated, camera, microphone and 2.4 GHz antenna fitted. Leave the slot empty. No external radio or battery is needed. Identify the new USB device even if its port has the same name.

1. Run the [read-only probe](SenseCard/README.md) three times empty. The user LED pin also selects the card, so replace any blink firmware first.
2. With power removed, fit a spare, disposable microSD card. For the later file test, choose one already formatted FAT32, up to 32 GB per [Seeed's storage guide](https://wiki.seeedstudio.com/xiao_esp32s3_sense_filesystem/). Repeat the probe three times before attempting file I/O. Keep media acquisition off for the baseline.
3. Compare [generated-data write, sync and readback times](SenseCard/File/README.md) before sizing a media queue. Check for long stalls as well as average throughput. A working SPI status command alone says nothing about the filesystem.

### From Seeed HaLow to LoRa and GNSS

Leave both LILYGO Ethernet cables unplugged. Disconnect USB from the two Seeed HaLow assemblies and the display C6. Prepare these three assemblies without power or batteries, then connect USB data cables.

1. A dedicated XIAO ESP32-S3 with the [kit radio](LoRa/README.md#choose-the-two-boards) on its board-to-board connector. Leave the camera board off. Use a spare S3 host if keeping the original Meshtastic installation.
2. A 4 MB XIAO ESP32-C6 fitted with the separate Wio-SX1262 carrier. We used a new C6. The display C6 can stay separate. Match the supply and ground pins. Fit a compatible supplied LoRa antenna to **each** radio before power.
3. A second XIAO ESP32-S3 with headers and the [L76K and its active antenna](Gnss/README.md). Use the 8 MB standard S3 or the 16 MB Plus. A second header C6 is also supported. Give the antenna sky view if practical. Missing satellite fix and missing serial data are different outcomes.

Identify which S3 has which carrier before flashing. USB identifies the host and cannot identify a plug-in accessory. If the two S3s are hard to distinguish, connect the LoRa kit first and the GNSS board last. No SD cards, Ethernet, batteries or extra wires are needed for this batch.

### What this batch settles

| Question | Test and decision |
| --- | --- |
| Can the firmware trust the attached part? | Match the physical board and flash size. Check the [SX1262 after a known command](LoRa/README.md#wired-probe-results) and read back both packet types. The host chip alone cannot identify the carrier. |
| Does serial activity mean a current fix? | Exercise waiting, no fix, valid fix, repeats and timeout. Compare a deliberate parser gap while bytes arrive with [unforced interruptions](Gnss/README.md#when-a-longer-live-run-failed). Expire from the last accepted observation. |
| Can delivery stop at radio TX completion? | [Reverse the two roles](LoRa/Pair/README.md#two-radios-on-the-bench), lose the last receipt, change the run ID and reset a listener. Keep a bounded retry budget and distinguish unconfirmed work. |
| How much must survive reboot? | [Fill the queue](LoRa/Delivery/README.md#eight-trials), reject overflow, restart after saving but before replying, then after a reply but before dequeueing. Restart both. Reopen the original state after refusing a different role and run. |
| Can a real observation cross both boundaries? | The USB host supplies a verified batch from the Plus once. The Wios transfer it over the air. Compare every reading, duplicate, total and remaining queue entry. [Eight unavailable observations still count as eight deliveries](LoRa/Delivery/README.md#did-zero-readings-arrive). |
| What did reliability cost? | Compare [image size, linked memory, task stack and round trip](LoRa/Delivery/README.md#measured-cost-and-outcome). Use the simpler example for replaceable observations. Add durable state when recovery of a specific history matters. |
| Does a larger ring preserve freshness? | [Stop the UART owner](Gnss/Backlog/README.md) while the Plus keeps receiving. A large buffer can hide a missed deadline. |
| What survives sleep? | Test [the ESP](TimerWake/README.md) and [the radio](LoRa/Sleep/README.md) separately. Then [wake the ESP on an interrupt](LoRa/IrqWake/README.md) and [receive real packets](LoRa/PacketWake/README.md). |

**After this bench.** Keep the same boards for a field range experiment only if independent power and a measured route are available. Test a cold GNSS start and obstruction separately. To combine GNSS and LoRa on one host, verify the L76K revision and shared pins below first. A real power interruption during a flash write needs controlled power switching. USB resets cannot settle it. Meshtastic interoperability needs a different protocol and firmware experiment.

### Handoff after the sleep tests

The [Plus backlog trial](Gnss/Backlog/README.md) finished and released UART1. After the timing trials we restored the 8 MB S3 [PacketWake listener](LoRa/PacketWake/README.md) and the 4 MB C6 [Pair sender](LoRa/Pair/README.md) and verified both startup rows in standby. Neither starts a transfer on power-up. These profiles can be used again without moving the Wios.

The GNSS assembly left the hub. The former display C6 now runs the [PowerBread meter](Power/README.md#first-meter-session) on the third port. With both outputs unloaded we checked the switch, channel order, timing and [recorder interruption](Power/README.md#what-if-the-recorder-closes-without-stop). Current calibration and radio energy measurements are deferred. The device reports a configured resistance, which does not establish the value fitted to the board.

For a later [power comparison](../Hardware/Power.md#first-meter-run), first verify the current scale and arrange one metered power path with independent control and logging. Start with the S3 receiver in the awake and sleep profiles and the C6 independently powered. Repeat the same eight observations. Count unique deliveries in both logs, keep the switch setting fixed and include the final wait. Record the supply trace from before the receiver starts until it returns to standby. Then meter the sender and compare a normal batch with a lost reply. Use the [offline calculator](Power/README.md) on each complete capture. Keep the synthetic example separate from the meter readings.

### Room Monitor on three boards

[Room Monitor](RoomMonitor/README.md#prepare-the-boards) uses the air monitor arrangement again. Keep one C6 on the SCD40, a separate C6 on the round display, and an 8 MB XIAO S3 as the BLE console. No camera, SD card or coin cell is needed. Verify each C6 by its assembly and USB identity before flashing. Both images pass the same chip and flash capacity checks. The [capture procedure](RoomMonitor/README.md#capture-a-complete-boot) keeps the early samples through Wi-Fi provisioning. [Two C6s, two browser views and the Pi](RoomMonitor/Trial/Bench.md) exercised the sensor, queue, display and flash under load. The combined trial used an 8 MB XIAO S3 previously paired with the LoRa kit as its BLE console. Confirm the 2.4 GHz antenna on the S3 itself. An external radio's sub-GHz antenna serves a separate connection.

Keep all three connected for [the station interruption and retry checks](RoomMonitor/Trial/Retry.md). Use the [sensor and display troubleshooting guide](../Hardware/Sensors.md#when-the-value-stops-changing) to distinguish a sensor stall from a network outage.

### Earlier combinations

Several experiments fit the earlier arrangement. [Sensor recovery](Control/Wifi/Recovery/README.md) runs the real sensor, display and subscriber together. [ConnectedLight](ConnectedLight/README.md) uses the display C6's onboard LED and the Sense as a BLE controller. The application leaves the panel idle. Restore the panel and BLE subscriber profiles when returning to the sensor. The [combined uploader](Control/Wifi/Upload/README.md) then runs without any physical change.

For [Preview](Preview/README.md), keep all three boards in place. The Sense streams camera test frames and subscribes to the sensor C6. The display C6 can temporarily run [LocalLink](LocalLink/README.md) if the Sense has a weak connection. The Pi needs a spare Wi-Fi interface in that arrangement. Restore the display and subscriber profiles afterward.

Use the [combined profile](Control/Wifi/Coexist/README.md) to keep both radios active and record on the Pi. Use the separate profiles below to isolate transport behavior.

The same three ports support the [BLE reading pair](AirBle/README.md) with no cable changes. Use the C6 with the SCD40 as the publisher and the 8 MB Sense as the subscriber. Clear the display source during the radio switch. Reflash the Wi-Fi sensor and supply the current address to the display when returning to HTTP.

The [round display tests](AirDisplay/README.md#round-screen-on-the-deck) ran on the C6 with headers. The [paired run](AirStation/History/scd40/README.md) used a separate C6 for the SCD40, replacing the original bare board. No SD card or RTC battery was installed. The [offline demo](AirDisplay/README.md#choose-a-profile) is available for touch and visual checks. Leave the radio modules and motors disconnected until their tests are ready.

### Handoff after the air monitor batch

On 15 December 2026 the [pressure trials](ConnectedLight/Bench/README.md#traffic-during-a-local-hold) and [upload experiments](Control/Wifi/Upload/README.md) were complete on these boards. The [delivery report](Control/Wifi/Upload/results/delivery.html) compares 27 readings on four fresh boots. A [failed handshake](Control/Wifi/Upload/Mismatch/README.md) also exercised history recovery. The ordinary coexist sender, round panel and BLE subscriber were restored. The final two-reading check reached both live readers and SQLite. The display source and BLE watch were then cleared. For the next radio session the display C6 can stay connected. Both other ports change together.

[Two recovery runs](Control/Wifi/Recovery/README.md), the [I²C error test](Control/Wifi/Recovery/Nack.md), [connection cancellation](AirBle/README.md), [outbound WebSocket client](SocketClient/README.md), [shared light](ConnectedLight/README.md) and [delayed HTTP responses](AirDisplay/README.md#how-long-can-an-http-poll-take) all fit the same three boards.

- A physical sensor disconnection remains a separate experiment. Retain the sensor C6 and Pi if planning it. The real unacknowledged transfers tested cleanup without changing any wiring.
- Quick taps during network stalls still need a person. The existing [guided tap and color test](AirDisplay/README.md#guided-touch-and-color-check) is a separate image. The display C6 can stay for the next batch.
- The [HaLow batch](#radio-decision) used both S3s. The display C6 could stay on the hub throughout. Verify each USB role again on the next change.
- The later combined media, HTTPS and authenticated history application still needs its own measurements and [security review](../Research/README.md#dedicated-security-review).

## Peripheral checklist

| Session | Connect | First check |
| --- | --- | --- |
| Air | Dedicated C6 + confirmed SCD4x | D4 SDA, D5 SCL, common ground, 3.3 V logic. Confirm breakout power separately. |
| Touch | Second C6 with headers + [round display](https://wiki.seeedstudio.com/get_start_round_display/) | Install with power off and USB-C facing outward. Enable display and backlight switches where fitted. Leave SD slot empty. |
| Media | Standard S3 Sense + expansion board | Use [SenseCheck](SenseCheck/README.md) for camera sensor ID, PSRAM, local JPEG checks and a separate microphone level test before streaming. |
| Commands | One C6 running a dial on the display + laptop or phone | Observe changes, stop and reconnect without a motor. A second C6 can later be the sender. |
| GNSS | Spare XIAO + [L76K](https://wiki.seeedstudio.com/get_start_l76k_gnss/) and its antenna | Use D7 RX and D6 TX, native USB console, initial UART at 9600 baud. Separate sentence reception from a valid fix. |
| LoRa | Existing assembled S3 kit, then a compatible second endpoint | Check model, connector, region and antenna. Use the [correct profile for each carrier](LoRa/README.md). A spare S3 host preserves an existing Meshtastic setup. |
| HaLow | Two XIAOs, each with a [Seeed module](https://www.seeedstudio.com/Wio-WM6180-Wi-Fi-HaLow-Module-for-XIAO-p-6395.html) and matching antenna | Verify the label, revision, regional settings and board profile on each. Test one as an AP and one as a station. |
| Motor and power | Later, after identifying controller and motor | Establish electrical limits, independent stop, output disabled on boot and a current-limited bench setup. Leave battery and motor disconnected in the software tests. |

## Pin conflicts worth catching early

- On the [round display](https://wiki.seeedstudio.com/seeedstudio_round_display_usage/), touch and RTC share D4/D5. The panel occupies the SPI bus, D6 handles backlight and D7 touch interrupt. The L76K UART wants D6/D7 too. Use separate boards first. To combine display and air later, check physical access to the bus, addresses, voltage and effective pull-ups before connecting the sensor.
- The [Sense microphone](https://wiki.seeedstudio.com/xiao_esp32s3_sense_mic/) uses GPIO42 for PDM clock and GPIO41 for data. Its [camera](https://wiki.seeedstudio.com/xiao_esp32s3_camera_usage/) also needs the expansion connector. Keep the Sense assembly and the [S3 radio kit](https://wiki.seeedstudio.com/xiao_esp32s3_%26_wio_SX1262_kit_for_meshtastic/) on separate hosts.
- Seeed [moved the L76K reset line](https://www.seeedstudio.com/L76K-GNSS-Module-for-Seeed-Studio-XIAO-p-5864.html) from D10 to D2. The old line can collide with SPI MOSI. Check the board revision before pairing GNSS and LoRa. The [standalone SX1262](https://www.seeedstudio.com/Wio-SX1262-for-XIAO-p-6379.html) and [assembled S3 kit](https://www.seeedstudio.com/XIAO-ESP32S3-for-Meshtastic-LoRa-with-3D-Printed-Enclosure-p-6314.html) need separate pin checks. Do not assume the same firmware or connector fits both.

## Radio decision

**Device check, 15 December 2026.** The [8 and 16 MB builds](HaLow/README.md) verified host communication with two MM6108 radios. Both hosts found 48 Canadian entries in the SDK. Both stopped when the driver needed the matching `CA` section in the module’s board file. The [station](HaLow/results/sense-ca-1.txt) and [AP](HaLow/results/plus-ca-1.txt) failed before either role was enabled. After the [local UDP tests](HaLow/Link/README.md), the lab location was confirmed as the United States. Both S3s now run `US` and passed [startup and USB recovery](HaLow/Link/README.md#verify-startup-without-association). With an [AP driver fix](HaLow/README.md#why-the-ap-crashed) they completed the [over-the-air exercises](HaLow/Link/README.md). The [telemetry follow-up](HaLow/Delivery/README.md#six-runs-on-the-seeed-pair) recovered all 16 generated readings in each of six runs. The two S3s were left idle on the [default delivery builds](HaLow/Delivery/results/images.json) after the last forced reboot. The C6 display was left alone.

A host swap cannot add a missing section to the same board file. For testing in Canada, use `CA`. [Ask the supplier](HaLow/Vendor.md) for matched radio data and installation requirements. Confirm both full module codes and antenna specifications before any RF test. A pair of C6 hosts would also need the [C6 profile](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/configs/sdkconfig.defaults.seeed_xiao_esp32c6-seeed_xiao_mm6108) and separate builds.

**Seeed media, 20 December 2026.** With the OV2640 camera and PDM microphone installed on the 8 MB Sense, both S3s ran the [direct HaLow media tests](HaLow/Media/README.md) using the same radio pins. Leave the SD slot empty. The Sense generated internal test bars, checked local PDM activity and sent test audio. The 16 MB Plus verified the stream. Neither endpoint needs the router or Ethernet. The [LILYGO bridge tests](HaLow/Bridge/Media/README.md) have ended. Disconnect both bridge cables before returning a switch to a shared LAN.

**LILYGO, 15 December 2026.** Both [T-Halow VER1 boards](HaLow/Lilygo.md) have a 16 MB S3 and a separate TX-AH. The [S3 example](HaLow/Uart/results/README.md) completed ten of eleven initial batches. [Later trials](HaLow/Bridge/Alongside/README.md) stopped early with and without concurrent network traffic. Both S3s finished at their USB prompts. The radios can stay paired and reconnect on power-up. Leave existing network uplinks alone and use spare interfaces for the [Ethernet test](HaLow/Bridge/README.md).

**Build check, 14 December 2026.** The [official component](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/idf_component.yml) requires IDF below 6.0. With the [community IDF 6 patch](https://github.com/siraisisatoru/esp-halow/commit/765f0316f0a6bbf433728bbbdbcb2a17f2d7c6d9) adapted to Morse Micro 2.14.3-esp32-1, both examples linked for the XIAO S3 and MM6108 on ESP-IDF 6.1.1 with GCC 15.2.0. The station app measured 1,123,472 bytes and the AP app 1,344,496 bytes. The two examples use different partitions and both name the output `sta_connect.bin`. Identify the role by the build directory and configuration. Both builds have an unset country code. Neither has been flashed.

Morse labels [AP mode alpha](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/include/mmwlan.h#L1968-L1976). Before deployment repeat the tests on the intended infrastructure AP and verify behavior without the lab patch.

The [Seeed listing](https://www.seeedstudio.com/Wio-WM6180-Wi-Fi-HaLow-Module-for-XIAO-p-6395.html) identifies the radio as FGH100M-H and calls out US-only availability and FCC certification. Check the actual model's authorization and regional settings where testing takes place. Fit the appropriate antennas before powering radio hardware.

For a supported revision, repeat the [device checks](HaLow/README.md#reproduce-the-device-checks) and follow the [pairing and recovery sequence](HaLow/Link/README.md#pairing-and-recovery). The original [AP](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/examples/ap_mode/main/app_main.c#L27-L63) has no DHCP or echo server. The original [station](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/examples/sta_connect/main/app_main.c#L49-L69) sends once to a fixed address. The `link` profiles use static addresses and test numbered UDP echoes or acknowledged TCP transfers. These short runs do not measure usable range or power consumption.
