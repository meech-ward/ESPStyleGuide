# Recovering a failed SCD4x batch

[The Wi-Fi sampler](../main/sample.cpp) uses one task to own the driver context, I²C device and bus. A stop can fail even after the requested readings were published. When it does, the driver still borrows the device. Keep the whole chain alive. On the next batch, finish the pending cleanup before creating another bus. An unrecovered bus returns its error once per attempt. The receiver must still acknowledge any queued readings before starting another batch.

The first failure goes back to the receiver. USB reports each failed operation as `SAMPLER step=… error=…`. A corrupted reading followed by a failed stop therefore reports the CRC error to the receiver and both errors on USB. A failed stop after a complete batch is itself the first failure.

## Run on the host

Build the [sensor profile](../README.md) once to fetch its pinned `jef-sure/scd4x` 0.3.0 driver, or set `SCD4X_DIR` to an absolute path to that component. From the workspace root run

```sh
./Examples/Control/Wifi/SamplerTest/check.sh
SANITIZE=1 ./Examples/Control/Wifi/SamplerTest/check.sh
```

This [test](check.cpp) links the actual C driver, [C++ reader](../../../components/air_reading/include/air_reading.hpp) and Wi-Fi sampler. It supplies simulated I²C transfers and a shared 100 Hz clock, observes driver allocations and checks handle ownership at every release. The sanitizer option enables AddressSanitizer and UndefinedBehaviorSanitizer. The expected errors printed during these checks are deliberate. [Room Monitor](../../../RoomMonitor/README.md#run-the-application-entry-point) uses the same [simulated bus](Fakes/bus.cpp) to check what the panel shows during failed cleanup and recovery.

| Simulated condition | Required outcome |
| --- | --- |
| Creation, device registration, driver allocation or start fails | No published reading or held handle |
| Sensor stops answering after the first or final requested reading | Completed readings survive. A retry while absent fails without opening a second bus. Reattachment allows the next batch to publish and release all handles. |
| Bad CRC followed by a failed stop | Return 265. Retain the driver until the next successful cleanup. |
| Device removal or bus deletion fails | Keep the unreleased handle and its owner. Retry only the remaining steps. |
| No new data | Stop waiting after the reader's 12-second acceptance deadline, before the driver's 15-second stall recovery fires. |

A second executable links the [coexist-nack instrumentation](../Recovery/nack.cpp) against that same driver object. The host build renames calls at compile time to reproduce the firmware's linker wrapping. Each scenario starts a new process to reset the one-shot fault.

- An ACK at `0x63`, a probe timeout or a failed address change must leave all four readings available. No sensor command may go to the spare address.
- A confirmed vacant address must produce six unacknowledged transfers in the driver's read, recovery and stop paths. The first batch returns 264 with two good readings and the handle restored to `0x62`. The next batch must issue STOP on that retained device before opening a new bus, publish three readings and release every handle.

Both host runs passed on 14 December 2026. The stalled batch took 1,319 virtual ticks including initialization and shutdown. In the [original failure scenario](../../../../Research/Trials.md#sensor-recovery), a failed read, a retry while absent and a retry after reattachment returned 264, 259, 259. The updated sampler returned 264, 264, 0 and released its handles.

These are simulated outcomes. The test cannot establish physical bus errors or timing. For teardown, it models the dedicated C6 I²C port 0 and ESP-IDF 6.1.1. Recheck the [device and bus release paths](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_driver_i2c/i2c_master.c#L1209-L1253) and [pin teardown](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_driver_i2c/i2c_common.c#L432-L460) before assuming that a failing deletion on a different port or SDK leaves a handle valid.
