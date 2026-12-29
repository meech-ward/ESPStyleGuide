# Which XIAO is on the bench?

[Hardware handbook](README.md) · [GNSS](Gnss.md) · [Sense camera and microphone](Sense.md) · [USB bench](../Examples/Bench/README.md)

**Identify the host, its flash capacity and the fitted accessory separately.** A Plus with a camera attached still needs the 16 MB flash profile. An 8 MB S3 with a LoRa kit still uses the `sense` USB profile. Neither profile tells the application which peripheral to drive.

## Choose a host and a build

| Physical board | ESP-IDF target | Bench profile and flash | A useful first test |
| --- | --- | --- | --- |
| XIAO ESP32-C6 | `esp32c6` | [`c6`, 4 MB](../Examples/Bench/results/round08/starter-c6.txt) | [One LED controlled over Wi-Fi and BLE](../Examples/ConnectedLight/README.md) |
| XIAO ESP32-S3, bare or with the kit radio | `esp32s3` | `sense`, 8 MB | [USB identity](../Examples/Starter/README.md#build-and-try-it) or the [wired kit probe](../Examples/LoRa/README.md#choose-the-two-boards) |
| XIAO ESP32-S3 Sense with camera and mic board | `esp32s3` | [`sense`, 8 MB](../Examples/Bench/results/round08/starter-sense.txt) | [Check the camera and mic separately](../Examples/SenseCheck/README.md#usb-console) with the SD slot empty |
| XIAO ESP32-S3 Plus | `esp32s3` | [`plus`, 16 MB](../Examples/Bench/results/round08/starter-plus.txt) | [L76K status](Gnss.md) with the header carrier |

The [C6](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) has a RISC-V application core, a separate low-power processor and an onboard 2.4 GHz antenna. Choose it for compact sensor and control work or when you need 802.15.4. The [S3 family](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) has two Xtensa application cores and 8 MB PSRAM. Choose it when frame buffers need that space. Plus doubles the flash while keeping the same PSRAM capacity. Check initialized PSRAM in the actual firmware before allocating frames.

**Keep the build profile separate from the USB selector.** For example, the [LoRa pair](../Examples/LoRa/Pair/README.md#reproduce) builds `s3-b2b` or `c6-header` to select the carrier wiring. The USB runner checks `sense` or `c6` to select the host. A matching ELF hash cannot settle the flash size. The two S3 USB checks above used the same ELF and 150,768-byte application length, yet the application headers and bootloader files differed.

## Map the header

Read the printed D number at the connector. Pass the **GPIO number** in the selected column to ESP-IDF. The grouped cells follow the same order as their labels. These are the common side pins in [Seeed's C6 pin map](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/#pin-map) and [three S3 pin tables](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/).

| XIAO label | Typical use | C6 GPIO | S3, Sense and Plus GPIO |
| --- | --- | --- | --- |
| D0 / D1 / D2 / D3 | General I/O | 0 / 1 / 2 / 21 | 1 / 2 / 3 / 4 |
| D4 / D5 | I²C SDA / SCL | 22 / 23 | 5 / 6 |
| D6 / D7 | UART TX / RX from the host | 16 / 17 | 43 / 44 |
| D8 / D9 / D10 | SPI SCK / MISO / MOSI | 19 / 20 / 18 | 7 / 8 / 9 |
| BOOT | Held low at reset for download | 9 | 0 |
| User LED | Active low | 15 | 21 |
| Native USB D− / D+ | Reserve for the console | 12 / 13 | 19 / 20 |

**A direct port of the C6 SPI numbers to the S3 puts clock and MISO on native USB.** Check the [C6](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-guides/usb-serial-jtag-console.html) and [S3](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/usb-serial-jtag-console.html) USB assignments before testing an adapter on another chip.

### Check the pins that do two jobs

- **The labels diverge after D10.** Seeed lists D11/D12 as GPIO42/41 for the standard S3 and Sense and GPIO38/39 on Plus. On Sense, the microphone uses GPIO42/41. Check the exact connector and board revision before assigning extra signals.
- **An LED can be a bus signal.** [Our C6 LED driver](../Examples/ConnectedLight/main/device.cpp) drives low for on. The [Sense startup check](../Examples/SenseCheck/README.md#check-startup-without-a-serial-connection) uses GPIO21, which some configurations share with SD chip select. Keep the slot empty for that check.
- **The antenna belongs to a particular radio.** The [C6 Wi-Fi setup](../Examples/components/bench_wifi/bench_wifi.cpp) drives GPIO3 and GPIO14 low for the onboard antenna. [Seeed's C6 switch](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/#hardware-overview) selects the external antenna with GPIO14 high while GPIO3 stays low. Fit the [S3's own 2.4 GHz antenna](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/#installation-of-antenna) before Wi-Fi or BLE use. A sub-GHz add-on needs its own matching antenna.
- **3V3 is the regulated output.** For a first test disconnect USB and battery before fitting an accessory, check its supply and logic levels against its own schematic, then use one USB data cable for power. Verify the assembly and antenna before reconnecting. Existing firmware may start immediately.

## First contact and recovery

1. [List the devices](../Examples/Bench/README.md#know-which-board-will-change) and identify the board by physical inspection and its private USB selector. Port numbers can change. If two boards look identical, connect one at a time. Close any other serial monitor.
2. Probe only the chosen board. A probe **resets** the ESP. Compare chip and detected flash with the intended build before any write. The [bench runner](../Examples/Bench/bench.py) checks both flash headers as well. Stop on a mismatch.
3. With the [USB diagnostic](../Examples/Starter/README.md#build-and-try-it) installed, send `HELLO` and `CHECK`. Expect matching physical and configured flash sizes and `END PASS`. Reset and repeat. The boot token should change while the ELF digest stays the same. Use the accessory's own probe next.

| Symptom | Next check |
| --- | --- |
| An LED lights but USB never appears | Try a known data cable and direct USB port. With power off, remove the expansion and retry the bare host. Add one part at a time. This isolates the change without assuming a failed board or inadequate supply. |
| USB vanishes as the application starts | Check the USB pins above, console configuration and sleep calls. To recover a powered board, hold BOOT, tap RESET, release BOOT, then list devices again. This enters the ROM downloader and preserves flash. Use [Seeed's C6 instructions](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) or [S3 instructions](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) to identify the buttons. |
| USB vanishes during sleep | Espressif documents a disconnect and reconnect across deep sleep. Light sleep can stall USB and require a physical replug. Check the wake reason on return. Avoid resetting just to reopen the console when testing retained state. [C6 sleep behavior](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-guides/usb-serial-jtag-console.html#sleep-mode-considerations) · [S3 sleep behavior](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/usb-serial-jtag-console.html#sleep-mode-considerations) |
| USB works but the first log line is missing | For an ordinary startup test, [open the console before resetting](../Examples/Bench/README.md#capture-the-first-application-line). Verify the application header and one boot before sending commands. |

The [three-board USB results](../Examples/Bench/README.md#device-evidence-14-december-2026) establish console, flash and reset behavior on the tested boards. They do not establish the current available to a stack of accessories, battery endurance or every combination of revisions.
