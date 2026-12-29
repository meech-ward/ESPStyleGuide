# XIAO ESP32-S3 Sense camera, microphone and microSD

[Hardware handbook](README.md) · [Round display and SCD40](Sensors.md) · [USB bench](../Examples/Bench/README.md#know-which-board-will-change)

**Identify the camera before choosing a streaming example.** The tested Sense reported 8 MB flash, 8 MB PSRAM and an OV2640 with PID `0x0026`. [Seeed also ships OV3660 and OV5640 variants](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/). Our [test-pattern streamer](../Examples/SenseStream/main/camera.cpp) checks the OV2640's own registers. On a different sensor, stop at the local check until you have verified that sensor's test-pattern control and output.

## First power-up

Disconnect power before seating the Sense expansion board. Leave its card slot empty. The [S3 Wio-SX1262 kit](../Examples/LoRa/README.md#choose-the-two-boards) uses the same expansion connector. Use a separate host for that radio.

1. Build `./check.sh sense` from the repository root. [Identify the device and flash the 8 MB image](../Examples/SenseCheck/README.md#build-and-identify-the-board). The 16 MB Plus also reports `esp32s3`. Verify the physical capacity separately.
2. Open USB Serial/JTAG at 115200. Send `HELLO` on its own line. Expect `flash=8388608 psram=8388608`. If PSRAM is missing, check the [octal PSRAM configuration](../Examples/SenseCheck/sdkconfig.defaults) before changing JPEG settings.
3. Aim the camera at a test card. Send `CAMERA` and wait for `END PASS`. Expect a model and PID followed by `acquired=12 returned=12 invalid=0`. This checks JPEG markers and dimensions. Focus and decoded image quality need a separate visual check.
4. Send `MIC`. Compare quiet with a brief non-speech tone. Look for 16,000 samples, changing levels, no clipping and no timeouts. The reported AC RMS is in sample units. Use `CHECK` to repeat both tests sequentially. Only counters and diagnostics leave the board.

[Four passes on a Mac](../Examples/SenseCheck/results-ov2640.txt) and [four through a powered hub on the Deck](../Examples/SenseCheck/results-ov2640-hub.txt) each returned all 48 frames and measured 64,000 audio samples. The Deck needed one console retry. Neither setup established what caused USB failures on the original host.

## Which pins are already in use?

These are **GPIO numbers** for the tested S3. The camera driver's D0–D7 mean its eight parallel data bits. The XIAO header's D0–D7 labels describe different signals.

| Function | GPIOs in signal order |
| --- | --- |
| Camera external clock, pixel clock, VSYNC, HREF | 10, 13, 38, 47 |
| Camera control SDA, SCL | 40, 39 |
| Camera data D0 through D7 | 15, 17, 18, 16, 14, 12, 11, 48 |
| Microphone PDM clock, data | 42, 41 |
| Sense microSD select, SCK, MISO, MOSI | 21, 7, 8, 9 |

[Seeed pin tables](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) · [Camera configuration](../Examples/SenseCheck/main/camera.cpp) · [PDM input](../Examples/SenseCheck/main/microphone.cpp)

## If one check fails

| Symptom | Next check |
| --- | --- |
| Light flashes once but USB never appears | With SenseCheck installed, look for the steady one-second idle blink. Compare the same base board with and without the expansion, removing power between changes. Keep host, port and cable fixed. A blink proves the input loop ran. Check USB enumeration separately. |
| Camera starts then stops returning frames | Start with one 64 KiB PSRAM buffer and 320 × 240 JPEG. Pair every successful grab with a return, including invalid frames. The [local check](../Examples/SenseCheck/main/camera.cpp) uses a scoped deleter. A missing return can starve the next grab. [Espressif's camera guidance](https://github.com/espressif/esp32-camera) explains the extra load of RGB and multiple buffers. |
| Microphone times out or returns a constant value | Check expansion seating, 42 for clock and 41 for input. Use [I2S0 RX for hardware PDM-to-PCM conversion](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/peripherals/i2s.html). Discard the first 100 ms as the example does. Each 20 ms block is 320 signed 16-bit samples, 640 bytes. |
| Local capture works but preview falls behind | [Pause a loopback reader](../Examples/SenseStream/results/diagnostics/README.md) before changing Wi-Fi settings. Count returned driver buffers, replaced previews, dropped audio blocks and complete records at the receiver separately. |

## Before inserting a card

GPIO21 drives the user LED and selects the Sense card on the documented board. **Remove the idle blink before using storage.** The slot also uses D8/D9/D10. [Seeed's storage guide](https://wiki.seeedstudio.com/xiao_esp32s3_sense_filesystem/) recommends FAT32 up to 32 GB and describes the J3 connection. Reserve those SPI pins for the first storage test. The round display's own slot selects on D2. Keep the two slot configurations separate.

All capture tests above used an empty slot. Flash the [read-only card diagnostic](../Examples/SenseCard/README.md) with the slot empty. Check the error first, then power down, insert a spare card and repeat. Identification and status work without a filesystem. These checks are built and host-tested. The physical slot still needs verification.

For a dedicated disposable card, the separate [generated file experiment](../Examples/SenseCard/File/README.md) times 256 writes of 4 KiB, syncs, closes and verifies the entire 1 MiB through a new file descriptor. It requires an explicit creation command. Test refusal of a second creation after restart. A mount failure alone is no reason to format a card.

Same-boot readback, byte verification after a full power cycle and capture under load need separate results. The last two remain future experiments. Count dropped blocks and returned frames while measuring the longest storage stall.

## From a local check to two consumers

[SenseStream](../Examples/SenseStream/README.md#what-crosses-the-network) sends hardware color bars and a generated tone paced by real microphone reads. [Two-viewer preview](../Examples/Preview/README.md) shares a send buffer between synchronous replies. [HaLow playback](../Examples/HaLow/Media/README.md#what-the-receiver-could-play) shows why receiving every block can still leave seconds of silence. These are controlled tests with synthetic content. Arrange the [dedicated review](../Research/README.md#dedicated-security-review) before moving to private media.

## Replay without hardware

From the repository root run `python3 -B Examples/Bench/replay.py` for [24 repeated checks](../Examples/Bench/results/sense.txt) and `python3 -B Examples/SenseStream/replay.py` for the [streaming trials](../Examples/SenseStream/results/README.md). Across 52 completed wireless sessions the camera returned all 2,160 frames, while 559 pending previews were replaced. Track both counts when diagnosing loss.
