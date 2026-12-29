# Wi-Fi HaLow on Seeed and LILYGO

[Hardware handbook](README.md) · [Seeed experiments](../Examples/HaLow/README.md) · [LILYGO setup](../Examples/HaLow/Lilygo.md) · [LoRa](LoRa.md)

**Decide where the application opens its socket.** Both boards have an ESP32-S3 on our bench. Their radio interfaces lead to different programs.

| What you want | Pick | Where data travels |
| --- | --- | --- |
| ESP-IDF sockets, a sensor upload or a camera stream directly from a XIAO | Seeed HaLow expansion with a Quectel FGH100M-H | The S3 runs the network stack and drives a Morse Micro MM6108 over SPI. |
| Connect two wired hosts through a radio pair | Two LILYGO T-Halow VER1 boards with RJ45 | Each TaiXin TX-AH handles the Ethernet path. The S3 talks to the modem over UART. |
| A small message between the LILYGO S3s with USB power only | [UART experiment](../Examples/HaLow/Uart/README.md) | Binary frames travel through the modems. We observed failures even with an established link. |

We tested matched pairs. [Mixed pairing remains open](../Examples/HaLow/Lilygo.md#can-one-replace-a-seeed-board). The Seeed example uses SAE with protected management frames. Our TX-AH pair used WPA-PSK. Verify channel and security support on both ends before designing around a mixed pair.

**Try it offline.** From the workspace root, `./Examples/HaLow/check.sh` runs host checks and replays both families' captures. It needs no radios or network credentials.

## Before powering either board

Check the module label, local operating region and antenna installation on each unit. Attach the matching antenna to the HaLow connector with power disconnected. An “860–930 MHz” marking covers the [FGH100M-H's 902–928 MHz band](https://www.quectel.com/product/wi-fi-halow-fgh100m-h/) but says nothing about gain or mounting. [Seeed lists a suitable antenna and adapter](https://www.seeedstudio.com/Wio-WM6180-Wi-Fi-HaLow-Module-for-XIAO-p-6395.html).

For the pictured US variants, consult the grants for [XMR2024FGH100MH](https://fccid.io/XMR2024FGH100MH) and [2AXPI-R900](https://fccid.io/2AXPIR900). Keep antennas at least 20 cm from people and check each grant's installation and multi-transmitter conditions. A stored radio profile can resume at power-up. Leave both RJ45 cables unplugged until the two endpoints are isolated.

## Seeed XIAO expansion

One photographed can reads `FGH100M-H`, ordering code `FGH100MHAAMD`. Both boards returned chip ID `0x00000306`. The chip ID cannot supply the second module's ordering code. The tested hosts were an 8 MB S3 station and a 16 MB S3 Plus access point. [Select the complete flash profile](../Examples/HaLow/README.md#rebuild-the-port) for each host.

**Check both power rails if receive works and transmit fails.** [Seeed's wiring guide](https://wiki.seeedstudio.com/getting_started_with_wifi_halow_module_for_xiao/) specifies 3.3 V for the digital section and 5 V for the transmit front end. Both arrive through the XIAO connector in the USB setup. With only 3.3 V, firmware can load and reception can work while the transmitter lacks rated power. If moving to battery power, verify both rails at the carrier under load before changing radio settings.

| Signal | XIAO label | S3 GPIO | Bench use |
| --- | --- | --- | --- |
| SPI clock, MISO, MOSI | D8, D9, D10 | 7, 8, 9 | Shared with the [Sense microSD socket](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/). Leave the card out for the tested media build. |
| Chip select, interrupt | D3, D2 | 4, 3 | Radio select and interrupt to the ESP. |
| RESET_N | D0 | 1 | Active-low radio reset. |
| WAKE, BUSY | D1, D4 | 2, 5 | Optional routes. Power saving is disabled in the tested profile. |

The [Morse Micro S3 profile](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/configs/sdkconfig.defaults.seeed_xiao_esp32s3-seeed_xiao_mm6108) assigns WAKE and BUSY even on boards with unpopulated links. Seeed's [V20 schematic](https://files.seeedstudio.com/wiki/wifi_halow/res/WI-FI_HALOW_FGH100M_EXT01_V20_SCH_PDF_240815.pdf) marks R10 and R17 unpopulated. Match the actual revision, including the [V30 drawing](https://files.seeedstudio.com/wiki/wifi_halow/res/WI-FI_HALOW_FGH100M_EXT01_V30_SCH_20241107.pdf), before relying on those signals. The bench [skipped BUSY](../Examples/HaLow/results/sense-1.txt). Verify electrical continuity with power disconnected before planning a radio wake test.

### Find the first failing stage

1. **Wired diagnostic.** Use `porting_assistant 8` or `porting_assistant 16` with the [build script](../Examples/HaLow/build.sh). [Capture the boot](../Examples/HaLow/README.md#reproduce-the-device-checks) to check the host bus, chip, firmware and board configuration file (BCF) without requesting a radio link. Expect ten passes, two steps without results and one skip. The reported 5,414 kbit/s measures SPI traffic.
2. **Country lookup.** A valid BCF can lack a country. The [manufacturer's manifest](https://github.com/MorseMicro/morse-firmware/blob/919f27a6dc2d46a988682d6ff64dd3fdb9ffc465/WHENCE.md) pairs `bcf_fgh100mhaamd.bin` with FGH100M-H (US). In the [Canadian startup test](../Examples/HaLow/README.md#why-startup-stopped), the host found 48 channels but the embedded BCF lacked `CA`. If the actual country is missing, stop there and [ask for supported board data](../Examples/HaLow/Vendor.md). Keep the module calibration and country matched.
3. **First packet.** `WIFI READY` invites USB provisioning. Require a numbered reply after association. Our AP crashed on the first UDP burst until a [local driver fix](../Examples/HaLow/README.md#why-the-ap-crashed). The ESP-IDF 6.1.1 port also uses a compatibility patch. Retest both changes when upgrading.
4. **Useful throughput.** The [verified TCP transfer](../Examples/HaLow/Link/README.md) moved 5 MiB over 20 connections at a median 0.720 Mbit/s. For a live stream, count deadlines too. In [two 5 fps trials](../Examples/HaLow/Media/README.md#what-the-receiver-could-play) all frames arrived, but one trial missed 268 of 500 audio deadlines.

## LILYGO T-Halow VER1

The date on the PCB matters. [LILYGO's version table](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/README.md#project) maps `V1.0 24-08-23` to VER1 and `V1.0 24-04-16` to VER2. The pairing procedures differ. Check the [radio corner markings](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/README.md#tx-ah-model-comparison) as well. The tested hosts both had 16 MB of flash.

**USB alone cannot ensure radio silence.** The modem can reconnect independently. One original S3 console reported a continuous transmit test. If transmission must be ruled out, leave an unfamiliar board unpowered. For a verified setup use the [`thalow` bench profile](../Examples/HaLow/Lilygo.md#what-changed-on-the-us-bench). Flashing or resetting the S3 leaves the modem's own firmware and saved settings in place.

| Symptom | Practical check |
| --- | --- |
| USB works but AT commands go unanswered | In the [bench app](../Examples/HaLow/Uart/main/main.cpp), `HELLO` checks the ESP. `RELAY` forwards commands. Verify ESP RX GPIO4 and TX GPIO5 at 115200 8N1. [LILYGO's AT sketch](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/examples/AT_test/AT_test.ino) and [factory header](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/examples/factory/utilities.h) disagree. Check RX first on a new revision. |
| Both boards wait after power returns | Query [version, mode, channel list and connection state](../Examples/HaLow/Lilygo.md#set-up-a-pair) on each. We found both in station mode once. Keep credentials and raw console output private. |
| CONNECT is lit but no message completes | Distinguish the two local modem acknowledgements from the peer's reply. [All three later ordinary batches stopped early](../Examples/HaLow/Uart/results/README.md#three-ordinary-failures-on-20-december). If the modem may still expect binary bytes, end the session and re-establish command mode before retrying. |
| Wired traffic seems to work with a radio down | Check for an alternate path. Use [two isolated Ethernet segments](../Examples/HaLow/Bridge/README.md#physical-switch-layout) and verify that unplugging a cable interrupts the test. Connecting both ends to the same LAN can form a loop. |

The [isolated bridge](../Examples/HaLow/Bridge/README.md) returned 400 of 400 UDP replies and transferred 5 MiB over TCP. That result belongs to the wired hosts. Neither HaLow pair has a measured range, current budget or battery lifetime on this bench.
