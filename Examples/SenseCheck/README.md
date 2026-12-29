# XIAO ESP32-S3 Sense peripheral check

Use the standard 8 MB XIAO ESP32-S3 Sense with the camera and microphone board seated. Connect USB for power and the console. Leave the SD slot empty. The firmware waits for a command and sends only measurements. No networking, SD writes or media streaming are involved.

## Build and identify the board

From the repository root, run `./check.sh sense`. The build targets ESP-IDF 6.1.1 and uses the stock [esp32-camera 2.2.0](https://components.espressif.com/components/espressif/esp32-camera/versions/2.2.0) driver. The [lockfile](dependencies.lock) records the resolved component versions.

Disconnect power before fitting the [Sense expansion board](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/). Recheck USB identity on every connection. Linux can immediately reassign a disconnected board's `ttyACM` number to a C6. For a bench with multiple boards, use the serial under `/dev/serial/by-id/` and verify the target chip and physical flash size before flashing. The 16 MB Plus uses different hardware.

## Check startup without a serial connection

Leave the SD slot empty. On some [Sense revisions](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) the user LED shares GPIO21 with the SD card's chip select. With SenseCheck installed, look for a steady one-second blink cycle on the user LED while the console is idle. A single flash at plug-in is inconclusive. The idle blink pauses during each measurement.

If the board blinks but no USB device appears, the application reached its input loop. If the blink disappears only with the expansion attached, investigate power, connector seating and startup before testing either sensor. Disconnect power before changing the assembly. Compare the same base board, cable and host port in both tests.

## USB console

Open the native USB Serial/JTAG console at 115200 baud. Keep it open and send one command per line. Wait for the response before sending the next command.

| Command | Result |
| --- | --- |
| `HELLO` | Firmware identity, SDK, physical flash size and initialized PSRAM bytes. Leaves both sensors idle. |
| `CAMERA` | Sensor name and PID, acquired and returned buffers, invalid frames, valid JPEG bytes, largest frame and elapsed time. |
| `MIC` | Sample count, time, range, AC RMS level, clipped samples and timeouts. |
| `CHECK` | One camera check, then one microphone check even if the camera failed. |

Each sensor command ends with `END PASS` or `END FAIL`. The memory line gives free internal byte-addressable memory, the lowest value since boot and the main task's remaining stack at its deepest observed use, in bytes.

- [Camera](main/camera.cpp) requests twelve 320×240 JPEGs using one 64 KiB buffer in PSRAM. Each borrowed buffer is returned before the next request, including on invalid frames. The check verifies reported dimensions, format and JPEG start and end markers. It does not decode images or assess focus. A null grab ends the test. A six-second limit stops new requests and the last in-progress grab may take up to four additional seconds.
- [Microphone](main/microphone.cpp) uses [GPIO42 for clock and GPIO41 for data](https://wiki.seeedstudio.com/xiao_esp32s3_sense_mic/). I2S0 converts PDM to 16 kHz mono PCM. The first 100 ms settle the filter. The next 50 blocks cover one second. A short read, timeout, constant level or fully clipped input fails the check. AC RMS is in sample units. Use a brief non-speech test tone to compare against quiet conditions. Changing levels alone cannot establish audio quality.

## Physical check on 14 December 2026

The application with the idle LED linked at 274,192 bytes with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, GNU C23, `-Os`, exceptions and RTTI disabled. The build uses 160 MHz CPU, octal 80 MHz PSRAM and 8 MB DIO flash.

[Four runs on the second Sense](results-ov2640.txt) passed on the Mac using the same cable that had produced USB errors on the original USB host. The Mac USB device tree showed an intervening hub. The board reported 8 MB each of flash and PSRAM. After one initial `CHECK`, three more ran on a single console connection. Each run stopped and released both drivers.

| Measurement | Observed |
| --- | --- |
| OV2640, 320×240, JPEG quality 12 | 48 buffers acquired and returned, zero invalid headers or end markers |
| Capture time per batch of 12 | 474,137–474,558 µs |
| Microphone | 64,000 measured samples across four one-second windows, no timeouts or clipping |
| Internal free memory after each check | 372,007 bytes each time |

### Powered hub on the Steam Deck

The [four additional checks](results-ov2640-hub.txt) used the same board and firmware through a powered hub with all three ESP serial ports open. The first console handshake timed out. The retry succeeded, as did three later console reopens. Across four checks the OV2640 returned all 48 buffers with zero invalid frames. Each batch took 473,988–474,696 µs. The microphone delivered 64,000 samples with no clipping or timeouts. Free internal memory returned to 372,007 bytes after every check.

On both hosts the tests ran sequentially with Wi-Fi off. No images or audio were saved. The hub and host changed together, so these results cannot isolate the cause of the earlier failures. A comparison on the original USB host would use the same powered hub, cable, board and firmware.
