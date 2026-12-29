# Replay a sensor read on the host

From `Examples/AirStation`, run `./DriverTest/check.sh` after either chip build.
The script compiles the managed [jef-sure/scd4x 0.3.0](https://components.espressif.com/components/jef-sure/scd4x/versions/0.3.0)
source directly. To use an extracted copy without a firmware build, run
`SCD4X_DIR=/path/to/component ./DriverTest/check.sh`. The test uses a host
C compiler with GNU C23 support and removes its temporary binary on exit.

The simulated SCD41 reports a pending conversion, then returns a bad CRC on
each of the three words in turn. The driver must preserve the caller's prior
values on all four reads. A final valid reply from [Sensirion's SCD4x
datasheet, table 11](https://sensirion.com/media/documents/48C4B7FB/67FE0194/CD_DS_SCD4x_Datasheet_D1.pdf#page=9)
must yield 500 ppm, 25.003 °C and 37.002% RH after rounding to three decimals.
The test checks command order and reply lengths through shutdown.

I²C, logging and FreeRTOS ticks are simulated. Wiring, bus timing, sensor
accuracy and the AirStation firmware loop still require separate checks.

[Deadline.cpp](Deadline.cpp) uses the same [C++ function](../../components/air_reading/include/air_reading.hpp) as AirStation and the Wi-Fi sender. It replaces the measurement call and clock, independently of the C driver replay. The check covers a delayed success, CRC error, 48 pending polls and successful reads ending one microsecond before or exactly at the 12-second cutoff. The last result is too late to publish.
