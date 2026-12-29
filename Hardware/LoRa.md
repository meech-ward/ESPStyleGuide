# Wio-SX1262 on the S3 kit and C6

[Hardware handbook](README.md) · [Wired probe](../Examples/LoRa/README.md) · [Two radios](../Examples/LoRa/Pair/README.md) · [Wi-Fi HaLow](HaLow.md)

**Choose the connector before choosing firmware.** Both Seeed schematics say “Wio-SX1262 for XIAO V1.0”. Look for the 30-pin socket or the two rows of seven header pins. USB identifies the ESP host. It cannot identify the radio carrier.

## Identify the assembly

| What you have | How to fit it with power disconnected | Tested profile |
| --- | --- | --- |
| [S3 Meshtastic kit](https://wiki.seeedstudio.com/wio_sx1262_with_xiao_esp32s3_kit/) with [30-pin J3](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Schematic_Diagram_Wio-SX1262_for_XIAO.pdf) | Use the board-to-board connector under the XIAO. Leave the side rows separate. Pins directly above one another can carry different signals. | `s3-b2b` on an 8 MB S3. The 16 MB `plus-b2b` probe was built only. |
| [Separate carrier, SKU 113010003](https://www.seeedstudio.com/Wio-SX1262-for-XIAO-p-6379.html) with [header schematic](https://files.seeedstudio.com/products/113010003/Wio-SX1262%20for%20XIAO%20V1.0.pdf) | Align 3V3, GND and VIN. Check the button on D0 and radio select on D4. | `c6-header` on a 4 MB C6. |

Before power, attach the correct regional antenna to the **Wio's** IPEX connector. The XIAO's own 2.4 GHz antenna connection serves a different radio. Existing firmware can transmit on boot. Check the actual module, antenna and operating country. For US installations covered by [Seeed's Z4T-WIO-SX1262 grant](https://files.seeedstudio.com/Seeed_Certificate/documents_certificate/113010003-FCC.pdf), maintain at least 20 cm from people and observe the antenna and transmitter co-location restrictions. The lab runs with Wi-Fi and Bluetooth off.

## Trace the signals

Use ESP GPIO numbers in IDF. The middle column gives the **header carrier's** XIAO labels. Directions are from the ESP's perspective. [GPIO19 and GPIO20](Xiao.md#map-the-header) carry SPI on this C6 and native USB on the S3.

| Signal | S3 kit GPIO | Header pin | C6 GPIO | What to look for |
| --- | ---: | --- | ---: | --- |
| SCK, MISO, MOSI | 7, 8, 9 | D8, D9, D10 | 19, 20, 18 | SPI mode 0 at 1 MHz in the examples. MISO returns status and data. |
| NSS | 41 | D4 | 22 | Active low. Keep command and data in one transaction. |
| NRESET | 42 | D2 | 2 | Pulse low, then wait for BUSY to clear. |
| BUSY | 40 | D3 | 21 | Input. Wait while high for ordinary commands. Wake is the exception. |
| DIO1 | 39 | D1 | 1 | Input. The packet example waits for an interrupt indication and checks its cause. |
| RF_SW1 | 38 | D5 | 23 | The packet example drives this high for reception and low for transmit. |

Cross-check the [S3 kit definition](https://github.com/meshtastic/firmware/blob/master/variants/esp32s3/seeed_xiao_s3/variant.h), [C6 pin table](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) and [tested SPI adapter](../Examples/LoRa/Pair/main/bus.cpp). The [module's internal DIO2 and DIO3](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Wio-SX1262_Module_Datasheet.pdf#page=7) control the RF switch and oscillator supply. The [packet configuration](../Examples/LoRa/Pair/main/radio.cpp) enables automatic DIO2 switching and sets the temperature-compensated oscillator supply to 1.8 V. That setting applies **inside the module**. Keep the carrier's 3V3 supply as wired.

**Check conflicts before stacking.** The [S3 Sense microphone](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) uses GPIO41 and 42, and its board takes the same socket. On the C6, the header carrier takes both usual I²C pins, D4 and D5. [Seeed moved L76K reset from D10 to D2](https://www.seeedstudio.com/L76K-GNSS-Module-for-Seeed-Studio-XIAO-p-5864.html). Those collide with MOSI and radio reset respectively on this header carrier. Keep the GNSS receiver on a separate host until its actual reset routing is known.

## Start with a wired test

1. Run `./Examples/LoRa/check.sh` from the workspace root to check the decoder and archived traces offline. To test a physical board, [build and flash the matching probe](../Examples/LoRa/README.md#verify-a-physical-board). This replaces any Meshtastic firmware on that ESP. The probe issues no receive or transmit command.
2. Look for `WIO ready mode=standby-rc type=lora`. Both boards passed [five resets each](../Examples/LoRa/README.md#wired-probe-results). At reset, both originally returned `0x2a`. [Semtech's status](https://github.com/Lora-net/sx126x_driver/blob/v2.5.0/src/sx126x.h) describes the previous command too. Explicitly request RC standby first, reject command errors, then verify the packet type changes from GFSK `0x00` to LoRa `0x01`. This catches a data line stuck low.
3. With both Pair images installed, [run the receive-only check](../Examples/LoRa/Pair/README.md#reproduce). A timed receive window tests DIO1 handling. A matching packet from the other board is the next test of the antenna path.

| Symptom | Next check |
| --- | --- |
| BUSY stays high | The example pulls the input up. Check seating, reset and the carrier map before increasing a timeout. |
| All-zero or all-one replies | Check NSS and MISO. If status makes sense but the selected type never changes, check MOSI and clock. |
| SPI passes, then `dio1-timeout` | Inspect DIO1 separately. The wired probe never waits for a packet interrupt. |
| RX completes but no packet is accepted | Compare both images, antenna connections, RF_SW1, channel, bandwidth, spreading factor, sync word, CRC and payload length. Pair expects 12 bytes and Delivery expects 20. |

## Which side is asleep?

- **SX1262 asleep.** [Wake the Wio with NSS](../Examples/LoRa/Sleep/README.md). BUSY stayed high during sleep on both carriers. The usual wait before every command would block the wake transaction itself. Read back the packet type after a fresh standby request. Cold wake returned GFSK even when the radio entered sleep in LoRa mode.
- **ESP in light sleep.** [Wake from DIO1](../Examples/LoRa/IrqWake/README.md). Read the ESP wake cause and the radio IRQ separately. If the line is already high, handle the event first. Keep a timer as a fallback. A receiver needs its external RF switch to keep working while its owner sleeps.
- **Both ends exchanging data.** [Verify the packets and replies](../Examples/LoRa/PacketWake/README.md) with a sleeping listener. On the S3 kit, keeping GPIO38's active configuration with `gpio_sleep_sel_dis(GPIO_NUM_38)` restored the [median received signal](../Examples/LoRa/PacketWake/README.md#a-successful-packet-count-hid-33-db) from −92 to −59 dBm, matching the awake control. All three series delivered 24 of 24 packets. Delivery alone hid the difference. We have not repeated that switch comparison with the C6 as receiver.

The [US pair trial](../Examples/LoRa/Pair/README.md#hardware-and-limits) used raw LoRa at 907.8 MHz, 500 kHz bandwidth, spreading factor 8 and a requested −9 dBm. [Suppressing the final reply](../Examples/LoRa/Pair/README.md#two-radios-on-the-bench) showed why a receiver may need to stay awake after its last delivery. If either end can restart, follow [one saved reading through both resets](../Examples/LoRa/Delivery/README.md#follow-reading-4). These tests cover nearby peers. Meshtastic and LoRaWAN interoperability, radiated power, operating range and battery life remain unmeasured.
