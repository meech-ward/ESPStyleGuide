# AirStation

One XIAO, one SCD4x and the USB console. [The firmware](main/main.cpp) prints six fresh CO₂, temperature and relative humidity readings, stops periodic measurement, then releases the device and bus. It uses no Wi-Fi, cloud account or persistent settings. A reset starts a new run.

## Bench setup

Use a known SCD40, SCD41 or SCD43 breakout with 3.3 V compatible I²C and external pull-ups. Check the breakout's supply requirements with power disconnected. The bare sensor can draw **205 mA peak at 3.3 V** according to [Sensirion’s electrical specifications](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=4). Check available current including the board. Avoid pulling SDA or SCL up to 5 V. Confirm an unfamiliar breakout's model before connecting its power pin.

| Breakout | [XIAO C6](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) | [XIAO S3](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) |
| --- | --- | --- |
| SDA | D4 · GPIO22 | D4 · GPIO5 |
| SCL | D5 · GPIO23 | D5 · GPIO6 |
| Ground | GND | GND |
| Power | Per breakout specification | Per breakout specification |

For an [Adafruit SCD40 or SCD41 breakout](https://learn.adafruit.com/adafruit-scd-40-and-scd-41/pinouts), connect VIN to the XIAO C6's [regulated 3V3 output](https://wiki.seeedstudio.com/xiao_pin_multiplexing_esp32c6/). Check any other breakout's supply input and I²C pull-ups against its own schematic. The SCD40 marking on the sensor does not identify the surrounding board.

Start with only the sensor on the bus. The app addresses `0x62` on I²C port 0 at 100 kHz. Leave the display, motors and radio add-ons disconnected. The first test requires no battery.

## Build from the workspace root

After [activating ESP-IDF](../../README.md#run-the-checks), choose the matching chip. The build includes the [managed driver](https://components.espressif.com/components/jef-sure/scd4x/versions/0.3.0/readme) also used by [the Wi-Fi sender](../Control/Wifi/README.md). The lock files are separate per target.

```sh
./check.sh latest
./check.sh air esp32c6
./check.sh air esp32s3
```

Each command starting with `./check.sh air` builds and runs a [host replay](DriverTest/README.md) against the actual C driver. The replay simulates the bus, ticks and log functions. It covers pending, corrupted and valid results. No board is programmed by these checks.

## On a dedicated test board

The separate flash operation replaces firmware and the partition table. Check the chip, board and port first. Use the selected C6 for this run.

```sh
# From the workspace root in the active SDK shell
python -m serial.tools.list_ports -v
# Set PORT to the identified C6 USB port before continuing
(cd Examples/AirStation/.build/esp32c6 && python -m esptool --chip esp32c6 --port "${PORT:?select the C6 port}" --baud 460800 write-flash @flash_args)
python -m serial.tools.miniterm "${PORT:?select the C6 port}" 115200
```

Reset once after opening the console if the start was missed. The native USB Serial/JTAG console shows `AIR target=...`, six numbered lines with elapsed milliseconds and units, then `AIR PASS`. Use Ctrl+] to exit. The 4 MB flash configuration fits the C6 and uses the lower 4 MB on larger S3 parts. The [16 MB Plus benchmark](../../Research/Performance.md#timed-on-s3) is a separate project.

## What success means

- **Fresh** — The [driver](main/idf_component.yml) reports an available measurement. Its normal periodic interval is about five seconds. Equal readings still count separately. Inspect the six elapsed times and the physical readings for plausibility.
- **Pending** — `ESP_ERR_NOT_FINISHED` keeps the owner polling every 250 ms. The [shared reader](../components/air_reading/include/air_reading.hpp) returns a value or an error using `std::expected`. A 12-second deadline per reading bounds acceptance. In-flight I²C calls and cleanup can finish later. This synchronous example belongs in a task that can wait.
- **Failed** — A bus, read, CRC, timeout or cleanup failure ends the test with `AIR FAIL`. A missing sensor should fail at probe on a correctly pulled-up bus. No fallback sample is published. If stopping fails, this one-shot test leaves the driver's borrowed handles intact until reset. The [long-running Wi-Fi sampler](../Control/Wifi/SamplerTest/README.md) retries remaining cleanup on the next request.
- **Scope** — Six successful reads and cleanup establish a smoke test. A device-side sample counter, calibrated accuracy, continuous acquisition, UI rendering and authenticated uploads need their own evidence. The [next experiments](../Experiments.md) define those boundaries.

## Bare C6 on the powered hub

On 14 December 2026, all five boots of the unwired 4 MB C6 returned `ESP_ERR_TIMEOUT` (263) at probe, printed `AIR FAIL` and published no samples. The [wireless version](../Control/Wifi/README.md) repeated the failure three times within one boot and reported an empty snapshot with the error. Preserve the driver error. A timeout alone cannot distinguish a missing device from a bus or wiring problem. The [earlier runs](../Bench/results/air.txt) used a different ELF. All five [repeats with the shared reader](../Bench/results/round08/air.txt) failed at the same step and produced no samples.

## SCD40 on the replacement C6

On 14 December 2026 the same AirStation image read an SCD40 at `0x62` on a different 4 MB XIAO ESP32-C6. [Three complete boots](results-scd40.txt) each returned six readings and passed shutdown. The first reading arrived at 4.630 s and the sixth at 28.320 s on each run. The 18 observations ranged from 960 to 1,207 ppm, 20.65 to 22.68 °C and 37.89 to 42.27% RH.

I [reset the C6 during another batch](results-scd40-restart.txt) after sample one. The next boot got its first fresh reading at 4.630 s and all six by 28.320 s. That makes four complete batches and one interrupted batch. Resetting the host left the sensor wired and powered. The test establishes communication and recovery. Calibration, breakout voltage limits and live bus loss need separate evidence.

Run `./check.sh` from the workspace root to [replay the USB captures](usb_replay.py) and the [two-board Wi-Fi test](History/scd40/README.md). Power down before changing wiring.
