# XIAO hardware handbook

[ESP-IDF C++ handbook](../Handbook.md) · [Runnable examples](../Examples/README.md) · [Three-port bench](../Examples/Hardware.md#three-port-bench)

**Start with the physical assembly.** An ESP32-S3 target can mean an 8 MB XIAO, a 16 MB Plus, a camera host or the processor on a LILYGO radio board. Read the host and accessory markings, check the flash size and connector, and pick one small test before combining drivers.

## Find the device

| What's on the desk? | First question | Smallest useful check |
| --- | --- | --- |
| [XIAO C6, S3 or Plus](Xiao.md) | Which GPIO does D4 mean here? Which S3 flash header? | [Identify the host](../Examples/Bench/README.md#know-which-board-will-change) and [map the header](Xiao.md#map-the-header). |
| [SCD40 breakout](Sensors.md#scd40) | Where do the I²C pull-ups go? Is the next conversion ready? | [Read six samples](Sensors.md#first-six-readings) with the network off. |
| [Round touch display](Sensors.md#round-touch-display) | Is the problem the panel, backlight, touch controller or rotation? | [Draw, tap, hold, slide and check color order](../Examples/AirDisplay/README.md#guided-touch-and-color-check). |
| [Sense expansion board](Sense.md) | Which camera is actually attached? Does anything else own the mic or card pins? | [Count frames and audio samples locally](../Examples/SenseCheck/README.md) before sending anything. |
| [L76K](Gnss.md) | Which reset trace? Are the bytes evidence of a recent fix? | [Test expiry while the UART is still receiving](Gnss.md#reproduce-a-stale-fix). |
| [Wio-SX1262 on an S3 or C6](LoRa.md) | Is this the header board or the kit with the board-to-board connector? | [Check standby and two modem types](LoRa.md#start-with-a-wired-test) before enabling RF. |
| [Seeed or LILYGO Wi-Fi HaLow](HaLow.md) | Which processor owns the link? What powers it? | Identify the [Seeed expansion](HaLow.md#seeed-xiao-expansion) or [LILYGO board](HaLow.md#lilygo-t-halow-ver1) before choosing a driver. |
| [Sleep and power](Power.md) | Did the processor wake, did its accessory wake and did USB return? | [Time the ESP](../Examples/TimerWake/README.md) and [test the Wio separately](../Examples/LoRa/Sleep/README.md). [Check the PowerBread outputs and channel order](Power.md#xiao-powerbread). |

## Three failures worth trying

- [Wake on a timer](../Examples/TimerWake/README.md#is-it-time-to-do-the-work). The S3 reported the right wake cause and still returned about 8.4 ms early.
- [Pause a GNSS reader](../Examples/Gnss/Backlog/README.md#three-boots-on-the-plus). The larger UART buffer had no overflow events. The old fix had still expired.
- [Sleep while listening](../Examples/LoRa/PacketWake/README.md#a-successful-packet-count-hid-33-db). All packets arrived, even with a 33 dB difference in the median signal reported by the S3.

## Before writing firmware

1. **Name the exact parts.** Record host, flash, fitted board, revision and any separate supply. A photo of the markings and both sides of a carrier can settle questions that a USB probe cannot.
2. **Make one pin table.** Map silk labels to GPIOs on the chosen host. Include resets, selects, interrupts, backlights, pull-ups, USB and anything the board wired permanently. Check voltage on each signal and the supply path for each load before connecting power. Follow the device chapter for antenna and region requirements.
3. **Decide what you expect to see.** Choose one test that distinguishes two plausible explanations. Changing the packet type catches a stuck read line. A touch report distinguishes an unresponsive panel from a controller that rejected a probe. A checksum and a new fix time distinguish fresh data from a repeated report.
4. **Preserve a recovery path.** Keep reset and boot accessible. Use the [bench procedure](../Examples/Bench/README.md) to identify the exact board before any flash. A failed write can leave the ROM loader usable even when the application will not boot. Recheck board identity, reflash the verified image and confirm a fresh application boot.
5. **Add one competing demand.** Try a second bus user, a stalled reader or a reboot with work pending. Compare the result to the isolated example. See [how to combine features](../Examples/Composition/README.md).

## Know what the evidence establishes

- A schematic describes a particular board revision. A driver default describes what the software will try. A passing device run establishes what that assembly did with that image.
- Firmware replays check archived observations. A host test can exercise the real parser and state decisions. Neither measures voltage, energy, RF range, camera focus or actual panel colors.
- Keep the smallest useful failure beside the successful run. Record software versions, settings, instrumentation and the observation that would disprove the proposed explanation. Strip device identifiers, coordinates, credentials and private recordings before sharing.

From the workspace root, `./check.sh guide` checks links in both handbooks and runs the [three C++ lessons](../Examples/Lessons/README.md). `./check.sh host` also tests application logic and device traces offline. Neither flashes a board.
