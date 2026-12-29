# Seeed L76K GNSS carrier

[Hardware handbook](README.md) · [XIAO pins](Xiao.md#map-the-header) · [Wio radio](LoRa.md) · [GNSS firmware](../Examples/Gnss/README.md)

**First check that reports arrive. Then check whether any report contains a usable fix.** A receiver indoors can keep sending healthy reports with no satellite fix. The example exposes those two facts without printing coordinates, satellite time or raw NMEA.

## Check the carrier revision

Disconnect USB and battery before fitting the carrier. Match 3V3 and GND on both boards, install the header sockets and connect the supplied active GNSS antenna. [Seeed's assembly photos](https://wiki.seeedstudio.com/get_start_l76k_gnss/) show the orientation. Reversing the board can damage either part. Start with the L76K alone and give its antenna a view of the sky.

| Connection | On the XIAO | S3 family GPIO | C6 GPIO |
| --- | --- | ---: | ---: |
| Receiver TX → host RX | D7 | 44 | 17 |
| Receiver RX ← host TX | D6 | 43 | 16 |
| Wake | D0 | 1 | 0 |
| Reset on original carrier | D10 | 9 | 18 |
| Reset after Seeed's change | D2 | 3 | 2 |

Seeed lists the [reset change on 6 December 2024](https://www.seeedstudio.com/L76K-GNSS-Module-for-Seeed-Studio-XIAO-p-5864.html). Check the actual routing or matching revision drawing before assigning control pins. A purchase date or a successful UART read cannot identify that wiring. The [original schematic, pages 2–3](https://files.seeedstudio.com/wiki/Seeeduino-XIAO-Expansion-Board/GPS_Module/L76K/109100021-L76K-GNSS-Module-for-Seeed-Studio-XIAO-Schematic.pdf#page=2) shows internal pull-ups on reset and wake. The working Plus example leaves both alone. Seeed's FAQ on driving D0 and D2 high addresses an RP2040 symptom. On S3, D2 maps to GPIO3, a [strapping pin](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/#strapping-pins) sampled at reset for JTAG selection. Check external pulls before assigning it.

### Before combining peripherals

| Other device | Conflict to resolve |
| --- | --- |
| [Round display](../Examples/AirDisplay/README.md#hardware-and-costs) | The backlight can occupy D6 and touch interrupt uses D7. Releasing D6 still leaves the touch interrupt and receiver TX on the same line. Keep the boards separate. |
| [Separate header Wio-SX1262](https://files.seeedstudio.com/products/113010003/Wio-SX1262%20for%20XIAO%20V1.0.pdf) | The original L76K reset shares D10 with SPI MOSI. On the newer L76K it shares D2 with the [Wio reset](../Examples/LoRa/Pair/main/bus.cpp). The Wio button also occupies D0. Keep these carriers on separate hosts unless the signals are physically isolated. |
| [S3 kit Wio on the 30-pin connector](../Examples/LoRa/README.md#choose-the-two-boards) | The kit uses GPIO42 for radio reset. The original D10 collision with MOSI still applies. Check the L76K revision and physical clearance. The kit's side holes can carry different signals from the XIAO header. Never bridge the two rows with through pins. |

Selecting another UART in software leaves the physical connections unchanged. The [three-board delivery test](../Examples/LoRa/Delivery/README.md#follow-reading-4) keeps GNSS on the Plus and the two Wios on their own hosts. The USB host supplies eight recorded availability observations to a sender. This checks delivery and recovery without claiming a single-board combination works.

## First read

Use the [build and flash instructions](../Examples/Gnss/README.md#repeat-locally) for the identified board. Start with `live`. [UART1](../Examples/Gnss/main/main.cpp) receives on D7 at Seeed's [default 9,600 baud](https://wiki.seeedstudio.com/get_start_l76k_gnss/), 8 data bits, no parity and 1 stop bit. The application leaves UART1 TX unassigned. Native USB carries the console. Host startup output can still appear on D6.

Expect `GNSS ready rx=44 baud=9600` plus the firmware digest on an S3, or `rx=17` on a C6. Then read two or more status rows. The module's green pulse indicator can help check reception independently of the ESP. Verify the actual serial reports before trusting a location.

| What changed? | What to check next |
| --- | --- |
| No header | Confirm the USB console and image. [Capture from reset](../Examples/Bench/README.md#capture-the-first-application-line) to catch the one-time header. |
| `bytes` stays zero | Check D7, ground, supply, carrier orientation, reset and wake routing. Changing sky view alone cannot fix a missing serial stream. |
| `bytes` rises while `other` rises | Valid NMEA sentences are arriving. Check that GGA (fix data) reports are enabled at the expected rate and use a [supported talker and format](../Examples/Gnss/main/receiver.cpp). |
| `rejected` or `errors` rises | `rejected` counts bad framing, checksum or field validation. Check baud and format. `errors` covers UART faults, read failure or a stalled owner. Check scheduling and buffering. The example flushes the parser on the latter path. |
| `reports` rises with `no_fix` | The UART path works. Check the active antenna, sky view and acquisition time. A no-fix report immediately revokes a previous good fix. |
| `repeats` rises or `timeout` appears | A repeated fix at the same UTC second cannot extend freshness in this 1 Hz example. Expire the last report after three seconds even if other bytes arrive. Only `fix` qualifies for a live satellite indicator. |

## Reproduce a stale fix

From the workspace root run `./Examples/Gnss/check.sh` offline. For a deliberate interruption, [flash the gap profile](../Examples/Gnss/README.md#run-on-a-dedicated-xiao). It drains and discards UART input for 4.5 seconds after five accepted reports. The receiver stays powered.

- In [four Plus trials](../Examples/Gnss/README.md#s3-plus-on-the-bench) the prior state expired at three seconds. The next accepted report arrived 430–440 ms after flushing the parser. Three trials recovered to `no_fix`, one to `fix`.
- In a [four-minute live capture](../Examples/Gnss/results/long-live.txt), the byte count rose from 96,870 to 97,586 during a timeout. Twelve other sentences and a repeated fix left the count at 142. The next accepted fix raised it to 143. Another [four-minute capture](../Examples/Gnss/results/alongside.txt) recorded 240 fixes without expiry.
- A [five-second UART stall](../Examples/Gnss/Backlog/README.md#three-boots-on-the-plus) left over 3 KB of queued data in the 8 KB ring without an overflow event. The last good report had expired. Check elapsed time before parsing and decide how much stale data you can discard.
- A display should retain the receipt time and age the state even when the UART task stops publishing. For history, record how many observations arrived. [Eight unavailable observations](../Examples/LoRa/Delivery/README.md#did-zero-readings-arrive) and a missing batch can both yield zero valid fixes.

These measurements cover one 16 MB Plus and L76K. The C6 and standard S3 GNSS profiles have build and host checks. A host reset can leave the receiver powered. Cold acquisition, position accuracy, the cause of the spontaneous gaps, physical antenna loss and energy per fix remain unmeasured.
