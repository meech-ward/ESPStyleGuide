# SCD40 and XIAO round touch display

[Hardware handbook](README.md) · [Sense camera and microphone](Sense.md) · [Air monitor example](../Examples/AirStation/History/scd40/README.md)

**Start with two C6 boards.** Run a local check on each before adding Wi-Fi. This lets you tell a pending CO₂ conversion from a slow request or a display problem. The [tested arrangement](../Examples/Hardware.md#three-port-bench) used a 4 MB XIAO ESP32-C6 for each role. The panel needed neither a coin cell nor a microSD card.

## SCD40

Disconnect power. Identify the breakout as well as the sensor. The SCD40 label tells you which commands you can use. The breakout schematic tells you how to power it.

| Signal | XIAO ESP32-C6 | XIAO ESP32-S3 |
| --- | --- | --- |
| SDA | D4 · GPIO22 | D4 · GPIO5 |
| SCL | D5 · GPIO23 | D5 · GPIO6 |
| Ground | GND | GND |

Check the [C6 pinout](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) or [S3 pinout](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/). On the [Adafruit SCD40 breakout](https://learn.adafruit.com/adafruit-scd-40-and-scd-41/pinouts), VIN can take the XIAO's 3V3 output. Adafruit's 3Vo is an output. Check any other board for its own regulator, level shifting, jumpers and pull-ups. Use 3.3 V bus levels. A pull-up to 5 V can exceed the [C6 input limit](https://www.espressif.com/sites/default/files/documentation/esp32-c6_datasheet_en.pdf#page=65).

**Budget for pulses.** At 3.3 V the sensor alone can draw up to 205 mA peak, even though its typical average in normal periodic mode is 15 mA. Allow for the ESP and other loads on the same regulator. Confirm external pull-ups on both lines, including any already present on the breakout. [Sensirion electrical specifications and wiring](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=4)

### First six readings

From the repository root build `./check.sh air esp32c6`. The [firmware](../Examples/AirStation/main/main.cpp) uses I²C port 0 at 100 kHz. [Flash the identified sensor board](../Examples/AirStation/README.md#on-a-dedicated-test-board) and watch the 115200 USB console after reset. Expect six numbered readings and `AIR PASS`. On [three boots](../Examples/AirStation/results-scd40.txt) the first arrived at 4.63 s and the sixth at 28.32 s. A [host reset during acquisition](../Examples/AirStation/results-scd40-restart.txt) also recovered with the sensor still powered. These results establish communication and shutdown. Accuracy and calibration need a reference instrument.

| Symptom | What to check |
| --- | --- |
| Probe timeout at 7-bit address `0x62` | Check D4/D5, common ground, supply, pull-ups and whether both lines can idle high. The [bare C6 also timed out](../Examples/AirStation/README.md#bare-c6-on-the-powered-hub). A timeout alone cannot identify the fault. |
| The first few polls yield nothing | Normal periodic updates take about five seconds. The [reader](../Examples/components/air_reading/include/air_reading.hpp) polls every 250 ms and stops accepting a reading after 12 s. Keep a pending conversion separate from a failed read. |
| A later batch refuses to start | A failed STOP can leave a driver holding the device. [Retry pending cleanup](../Examples/Control/Wifi/main/sample.cpp) before opening a new batch. This [recovered on the C6](../Examples/Control/Wifi/Recovery/Nack.md) after an intentionally unacknowledged transfer. A physically disconnected sensor remains untested. |
| Temperature seems high inside a case | Compare with a reference after the finished assembly reaches thermal equilibrium. Local heat and airflow affect the temperature offset used for humidity and temperature. Adjusting it does not calibrate CO₂. [Sensirion §3.7](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=10) |

For a battery design, account for the [periodic measurement and stop timing](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=9). Allow 500 ms after STOP before another command. The [single-shot mode](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=19) requires an SCD41 or SCD43. Include sensor current during host sleep in your power measurements.

## Round touch display

With power disconnected, fit the C6 so its USB-C connector [points outward](https://wiki.seeedstudio.com/get_start_round_display/). Enable the D6 backlight switch where fitted. Start with `./check.sh display demo`, then [flash the matching profile](../Examples/AirDisplay/README.md#choose-a-profile). The screen should settle on **812 PPM** with a DEMO label. These are fixed values.

| Function | XIAO pins | C6 GPIOs |
| --- | --- | --- |
| GC9A01 select, data/command, backlight | D1, D3, D6 | 1, 21, 16 |
| SPI clock, MOSI | D8, D10 | 19, 18 |
| Touch and RTC SDA, SCL | D4, D5 | 22, 23 |
| Touch interrupt, active low | D7 | 17 |
| Optional microSD select, MISO | D2, D9 | 2, 20 |

[Seeed's display pin map and switch settings](https://wiki.seeedstudio.com/seeedstudio_round_display_usage/) · [Tested C6 panel configuration](../Examples/AirDisplay/main/panel.cpp)

- **Dark screen.** Check backlight and use an explicit fitted-panel profile. The original auto-detect profile can skip the SPI display when the I²C touch probe fails. SPI completion alone cannot confirm visible pixels.
- **Missing touch at startup.** [ESP-IDF probes with a write address](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/peripherals/i2c.html#i2c-master-probe). Try [the five-byte read](https://github.com/Seeed-Studio/Seeed_Arduino_RoundDisplay/blob/main/src/lv_xiao_round_screen.h#L117-L174) when D7 goes low. On our C6, `0x2e` failed the probe yet [251 reads succeeded](../Examples/AirDisplay/results-touch.txt) through the first result screen. The [RTC](https://www.nxp.com/docs/en/data-sheet/PCF8563.pdf#page=3) acknowledged at 7-bit address `0x51`. Timekeeping and battery retention remain untested.
- **Colors or axes look wrong.** Run [the guided test](../Examples/AirDisplay/README.md#guided-touch-and-color-check) with `./check.sh display touch`. Five targets, a hold, a slide and operator-confirmed red, green, blue order passed. Recheck on a different panel before copying a coordinate transform.
- **Tight on RAM.** A full 240 × 240 RGB565 buffer needs 115,200 bytes. The panel owner uses one 4,800-byte strip and waits for DMA completion before reusing it.

## When the value stops changing

Read the **boot, sequence and age** before blaming a sensor. Successive conversions can produce equal numbers. A panel can retain a value through a fault, and the phone can be connected while the reading ages. Compare the same identity at three points.

| Observation | Next check |
| --- | --- |
| USB sequence advances but the panel stays on one reading | Check the selected sender and its [panel reply](../Examples/RoomMonitor/README.md#compare-three-readers). Inspect the panel's link state and age. |
| USB reports failed reads or cleanup and the panel retains the last good value | Watch for a new conversion after the driver recovers. The [simulated outage](../Examples/RoomMonitor/results/app.txt) retains number 3 and resumes at 4. It cannot predict the error code from a physical cable fault. |
| USB and panel advance but the recorder has a gap | [Compare offers with receipts and stored rows](../Examples/RoomMonitor/Archive/README.md#account-for-one-boot). A missing destination can drop a conversion before any request. A lost response can leave a stored row. |

The [earlier three-board run](../Examples/Control/Wifi/Upload/README.md) tested separate sensor, display and BLE reader assemblies. The new [Room Monitor trial](../Examples/RoomMonitor/README.md#first-device-run) adds settings edits during acquisition. In the [C6 trial](../Examples/RoomMonitor/Trial/Bench.md#which-readings-survived) the sensor produced five readings before clock setup. While the archive was slow, sequence 13 advanced the warning despite being refused by the full queue. Use the acquisition log to diagnose a sensor gap. Receiver history alone cannot establish one.

On the [same C6 pair during a Wi-Fi outage](../Examples/RoomMonitor/Trial/Retry.md#hold-just-the-monitor-offline), the sensor kept converting and the S3 still read it over BLE. The display retained 6 with an offline indicator and showed 14 after recovery. The Pi never stored 7–13. If you see this combination, check the station’s disconnect and lease events before changing the sensor wiring.

### The monitor rejoined but the panel says offline

Look for a lease on the **sensor board**, then a fresh response and a newer conversion on the **display board**. The monitor has to regain the address selected on the display. All [six controlled drops](../Examples/AirDisplay/Reuse/Recovery.md) recovered, but the first live view came 2.675–4.989 seconds after the command. In one case the very next poll failed again. Verify several polls before moving a cable.

A single offline indication does not diagnose a Wi-Fi disconnect. During [960 polls without requested interruptions](../Examples/AirDisplay/README.md#compare-new-and-persistent-connections), ten attempts failed and all ten recovered on the next poll. Reusing TCP cut the number of opens but left typical successful request time near 245 ms. Check the network worker separately from rendering and the original conversion age.

### The screen missed ten minutes. Did the recorder?

[On the same three boards](../Examples/OfflineStorage/Delivery/README.md) we disconnected only the sensor C6 from Wi-Fi. The S3 stayed connected over BLE and the panel's C6 stayed on the access point. The screen retained reading 4 and aged it to 607 seconds. Its next live value was 132. The sensor C6 had saved 127 readings locally while offline. The Pi eventually stored every conversion, including those the screen skipped.

When diagnosing a gap, compare the monitor's boot and sequence with the panel's retained identity, local save and release rows, then the recorder's committed values. A reboot can start another sequence 1. Keep both boot IDs. On the 4 MB XIAO the [persistent build](../Examples/OfflineStorage/Comparison/partitions.csv) reserves 256 KiB of internal flash on the sensor C6. This test used no display SD card.

### What should recover first?

During [two ten-minute holds six hours apart](../Examples/OfflineStorage/Endurance/README.md#twelve-hours-on-the-bench), the S3 completed 20 BLE reads per hold while the display C6 retained one reading to age 607 seconds. Each time the display resumed on the newest available conversion. The sensor C6 still needed roughly another 100–114 seconds from its new lease to retire the backlog. Keep the receiver running through that interval. Check for a matching final release at depth zero.

The [hourly comparison](../Examples/OfflineStorage/Endurance/explore.html) separates each forced outage from the time between outages. Even in those intervening windows the display reported 183 offline polls, with at most two in a row. Check the station events, poll numbers and sensor sequence before substituting a board.

### The display is live, but is there a history?

Check the monitor’s `outbox`, `queued`, `sent` and `dropped` fields while the sequence advances. With 3,969 readings pending, the [traced C6](../Examples/OfflineStorage/Backlog/README.md#which-readings-reached-the-round-display) showed all 734 conversions live on the round display. The first 12 never reached flash. Seeing the latest ppm proves the display path worked for that reading. Check that the corresponding boot and sequence made it to the recorder before using the history.

If `flash_full` increases, check whether releases are advancing. If `unavailable` increases with `destination`, preserve the old queue and [verify the recorder identity](../Examples/OfflineStorage/Snapshot/README.md#what-a-receiver-change-looked-like). A new server certificate signed under a different lab CA needs an explicit migration here. The sensor and its I²C wires can be fine in both cases.

### USB disappears while resetting the sensor board

A missing USB reply says little about the flash write. Stop the serial reader, identify the board again and [preserve the queue](../Examples/OfflineStorage/Snapshot/README.md) before clearing it. Two interrupted [C6 reset trials](../Examples/OfflineStorage/Restart/README.md#when-the-usb-port-disappears) left 63 and 64 pending values. Even on the same hub a reset can land either side of a commit.

A slow release while the SCD40 is idle can come from the storage call itself. With the radios idle, [spacing releases apart](../Examples/OfflineStorage/Pacing/README.md) raised median time from 0.356 to 6.449 ms on this C6. Check timing around the operation before changing the sensor poll interval.

## Before combining accessories

The display's D6/D7 conflict with the [L76K UART](../Examples/Gnss/README.md). Touch, RTC and the SCD40 have distinct addresses, but both example apps create I²C port 0 and assume ownership. For one host, check physical access and effective pull-ups, then create one bus and add each device to it. Keep the bus alive when the sampler stops.

The card slot shares SPI with the panel. The current display driver disables MISO. To add storage, connect D9 in the bus configuration and follow [ESP-IDF's shared SD startup sequence](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/peripherals/sdspi_share.html). Hold LCD select inactive and bring the card into SPI mode before exchanging panel data. Test from power off because the card can stay in SPI mode across an ESP reset. Shared storage and single-board air monitoring are future tests.

## Replay without hardware

Run these from the repository root. The first two check acquisition order and timing. The last replays the five contacts, hold, slide and color choice.

```sh
python3 -B Examples/AirStation/usb_replay.py Examples/AirStation/results-scd40.txt
python3 -B Examples/AirStation/usb_replay.py Examples/AirStation/results-scd40-restart.txt --boots 1 --interrupt
python3 -B Examples/AirDisplay/check_touch.py
```
