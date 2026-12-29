# Storage and drivers

[ESP-IDF guide](../ESP_IDF.md) · [Portable result types](../STYLE_GUIDE.md#handle-failure-at-the-decision)

A setting can be absent. A conversion can be pending. In both cases, the caller needs to know whether the operation failed before deciding what to display.

[Read a setting](#make-a-failed-read-distinguishable) · [Propagate an error](#return-the-right-kind-of-error) · [Save a setting](#when-a-save-fails) · [Wait for a sensor](#pending-sensor-data) · [Recover after failure](#when-cleanup-also-fails) · [Check a peripheral](#check-peripherals-independently) · [Sleep and wake](#what-actually-woke-up)

## Make a failed read distinguishable

In the [brightness example](../ESPStorageLab/README.md), the application initializes NVS and chooses a fallback. `load(fallback)` opens the namespace read-only. The [client](../ESPStorageLab/Examples/Settings/main/main.cpp) changes its in-memory LED level only after a successful result.

| Observation | Decision |
| --- | --- |
| Saved byte, including zero | Use the saved level. |
| Namespace missing on first use, or key confirmed absent | Use the fallback without writing it. |
| Wrong type, inconsistent result or another storage failure | Report the failure and leave the current level alone. |

**Check the SDK behavior a mock assumes.** ESP-IDF 6.1.1 can [report a miss for a key of the wrong type](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/host_test/nvs_host_test/main/test_nvs.cpp#L4623-L4627). The [shared reader](../ESPStorageLab/components/brightness/lookup.cpp) resolves the ambiguity using the [NVS API](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/storage/nvs_flash.html).

1. Try `nvs_get_u8`. Only `ESP_ERR_NVS_NOT_FOUND` warrants `nvs_find_key`.
2. A second miss confirms absence at this boundary. Propagate other probe failures.
3. If the probe finds a different type, report a mismatch. A byte found after a miss is inconsistent. Serialize writers across both calls.

These decisions use the status NVS exposes. A second miss cannot rule out [lower-level errors hidden by the SDK](../ESPStorageLab/README.md#why-a-miss-needs-a-second-check).

### Who owns the handle?

Read once and share the resolved level. [Opening an NVS handle](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_api.cpp#L311-L321) allocates memory. If you pass an existing `nvs_handle_t` to `lookup(handle)`, you still own it. Keep it valid throughout the call. Keep storage access out of sampling and display loops.

For ownership across several operations, the built-in [`<nvs_handle.hpp>`](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/include/nvs_handle.hpp#L389-L404) works with exceptions off. `nvs::open_nvs_handle("display", NVS_READONLY, &err)` returns a `unique_ptr`. Check `err` if empty. Apply the same miss policy with `get_item` and `find_key`. For writes, open read-write and check both `set_item` and `commit`. [The argument type determines the stored type](../Research/Native/probe.cpp). Use `std::uint8_t{64}` for a byte. A plain `64` selects `I32`.

### Return the right kind of error

Preserve `esp_err_t` while it matters. Use [ESP_ERROR_CHECK](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/error-handling.html) only where terminating the program is an appropriate response. A library usually lacks the context to make that decision. Include the operation and useful device context in a diagnostic at the point of action. Treat a storage format change, reset or erase as a separate product decision.

**Check the return type of the enclosing function.** A function forwarding the status of `nvs_commit` can return `esp_err_t` directly. Test a status with `status != ESP_OK` and a C++ result with `!result` to enter the failure path. A zero SDK status means success. A command returning `std::expected<void, esp_err_t>` signals success with `return {};`.

| Function returns | Propagate a failed `saved` lookup |
| --- | --- |
| `esp_err_t` | `return saved.error();` |
| `std::expected<T, esp_err_t>`, including `T = void` | `return std::unexpected(saved.error());` |

Keep [`ESP_RETURN_ON_ERROR`](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_common/include/esp_check.h) in status-returning functions. It returns a bare integer, which can [construct a successful value](https://eel.is/c++draft/expected.object.cons) in an `expected` carrying a number or even an optional byte. The [compiler checks](../Research/Modern/check.cpp) reproduce both conversions. Test an actual error code and verify the returned error and the caller's state.

The reader makes absence explicit inside a successful result. Here is the complete `lookup` function from the [implementation](../ESPStorageLab/components/brightness/lookup.cpp). Its private `read_byte` does the type check above. Compare the [startup caller](../Cpp/Results.md#put-the-default-where-it-belongs), which chooses the fallback and passes it to `load`.

<!-- excerpt: ../ESPStorageLab/components/brightness/lookup.cpp -->
```cpp
std::expected<std::optional<std::uint8_t>, esp_err_t> lookup(nvs_handle_t settings) {
    std::uint8_t saved{};
    const auto status = read_byte(settings, saved);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        return std::nullopt;
    }
    if (status != ESP_OK) {
        return std::unexpected(status);
    }
    return saved;
}
```

Run `./ESPStorageLab/check.sh` from the workspace root. The [simulated tests](../ESPStorageLab/Tests/Lookup.cpp) check the reader and both callers. Loading a saved zero takes one open, one read and one close. A missing namespace stops at open. Only a miss from `nvs_get_u8` adds a probe. Check the value and its source as well as the calls. Use [the SDK host checks](../README.md#run-the-checks) to test the NVS behavior the simulation assumes.

## When a save fails

The LED is at 25. A user tries to save zero. The [panel](../Research/Settings/main/panel.hpp) applies zero only after the setter and commit both succeed. Its [host test](../Research/Settings/check.cpp) checks the reply, the active level and the next edit.

- If opening the handle fails, report the error, keep 25 and allow another request.
- If the setter or commit fails, report the error, keep 25 and mark the stored value uncertain. This panel blocks further edits until restart.

**A miss in the failed session cannot justify a fallback.** In the [ESP-IDF 6.1.1 Linux emulator](../Research/Storage.md#interrupted-save), two interrupted setters returned the same flash error. Even with a fresh handle, both lookup calls missed each time. The ordinary reader chose 64. Reinitializing NVS restored 25 in one run and zero in the other.

For a product that must accept another edit, choose who owns recovery.

- **Shared partition.** Stop all users and close their handles before deinitializing it. Check each recovery step before reopening. In the [second reader experiment](../Research/Storage.md#shared-partition), restarting NVS closed a handle in another namespace even when the failed edit wrote nothing.
- **Dedicated partition.** The [room monitor](../Research/Storage.md#a-lost-confirmation) reserved 16 KiB. On the next valid request it reinitialized its partition and tried the new value once. Finish publishing one edit before starting another. Leave the state lock free during flash work, then merge the result into current state so intervening readings survive.

**Interrupt the next save too.** Check the real caller’s reply, [live state](../Cpp/Results.md#separate-the-command-from-the-setting), a second reader and a fresh startup. In the [emulated recovery trials](../Research/Storage.md#nvs-recovery), initialization sometimes succeeded but opening the handle failed. The corrected owner kept uncertainty visible and scheduled recovery for the next explicit edit. In 22 of 231 restart trials a failed second edit survived. With the write limit lifted, all 231 explicit third requests in the companion trials succeeded.

The [C6 test](../Research/Storage.md#a-lost-confirmation) injected an error **after a successful commit**. The monitor kept using 400 ppm, rejected 399 and restored 900 on restart. This tested lost confirmation. Physical power loss remains untested.

## Pending sensor data

| What the caller asks | What the owner does |
| --- | --- |
| Is a value ready now? | An immediate poll can return an empty optional while conversion is pending. Preserve a driver failure separately. |
| Give me the next fresh reading | [AirStation](../Examples/AirStation/main/main.cpp) waits on `ESP_ERR_NOT_FINISHED` and returns `std::expected` with a value or a failure. |

A deadline for accepting a result does not cancel an in-flight driver call. Keep blocking reads away from callbacks. Tell the caller when the owner may still be busy.

When both layers have timers, establish which acts first. With the [SCD4x sampler](../Examples/Control/Wifi/SamplerTest/README.md), the reader stops accepting a result after 12 seconds. A stalled conversion on the simulated bus ends the batch before the driver's 15-second recovery. A new batch first completes any outstanding shutdown. The [C6 USB runs](../Examples/AirStation/README.md#scd40-on-the-replacement-c6) took 4.630–4.900 s between fresh results including polling. This measures the caller’s wait. Time individual I²C transactions separately when budgeting bus occupancy.

Before adopting a wrapper, exercise the underlying component with one valid, one pending and one invalid response. The [SCD4x replay](../Examples/AirStation/DriverTest/README.md) feeds published bytes through the actual driver and corrupts each checksum in turn. Its fake bus cannot establish electrical timing. From the workspace root, `./check.sh air esp32c6` builds the application and runs that host replay.

### When cleanup also fails

Keep the driver's reason when several faults look alike. An [unwired C6](../Examples/Bench/results/air.txt) timed out on all five I²C probes. A timeout can also occur on a wired bus. Report the failed operation and status, keep prior data visibly stale and never publish the zero-initialized destination as a successful reading.

The [Wi-Fi sampler](../Examples/Control/Wifi/main/sample.cpp) prints each failure on USB and returns the first error to the receiver. A remote client sees only the numeric status today. Coordinate a richer reply with every parser, including the display.

Give the owner a path to finish cleanup. During a [C6 I²C failure](../Examples/Control/Wifi/Recovery/Nack.md), both the read and the first STOP returned `ESP_ERR_INVALID_RESPONSE` (264). The sampler retained the handle. On the next START it retried STOP, released the device and bus, then opened a new batch. The next three readings reached SQLite, BLE and the display on the same boot.

The fixture temporarily redirected the local handle to an unused address. The SCD40 stayed powered and connected. A cable pull may give a different result. [Record unsuccessful requests separately](../Examples/Control/Wifi/Recovery/README.md) because a failed conversion never receives a reading ID. Keep the fault visible across retries until a fresh measurement arrives.

### Check peripherals independently

On the [round screen](../Examples/AirDisplay/README.md#round-screen-on-the-deck), the clock acknowledged over I²C while the touch controller did not. A single probe had disabled the separate SPI display. Give explicitly fitted hardware its own startup path and preserve each operation's result.

In the [guided test](../Examples/AirDisplay/README.md#guided-touch-and-color-check) the same probe failed before 251 successful touch reads through the color choice. A later invalid report illustrates why bus completion and valid input deserve separate counters. The device logged coordinates. The operator verified the color order. Exercise the documented operation before treating a probe failure as proof that a peripheral is absent.

### What actually woke up?

Check the processor’s wake cause, the peripheral’s pending event and the application’s result independently. [With one interrupt route disabled](../Examples/LoRa/IrqWake/README.md), the event was still present when the fallback timer woke the processor. An accepted packet may also be a duplicate.

- **Peripheral asleep.** The [SX1262](../Examples/LoRa/Sleep/README.md) holds BUSY high during sleep. The ordinary SPI precondition would prevent wake forever. Give the driver a named wake operation that initiates wake first, bounds the subsequent wait and checks a real readback. Keep normal command checks in place elsewhere.
- **Processor asleep, peripheral listening.** Check every pin needed to keep the receive path working. The [S3 kit](../Examples/LoRa/PacketWake/README.md#a-successful-packet-count-hid-33-db) delivered 24 of 24 first attempts with either sleep configuration. Keeping GPIO38 active changed the receiver’s median packet RSSI from −92 to −59 dBm. This was one board and position. The [header C6](../Hardware/LoRa.md) routes the switch differently.

Use a [deadline](../Cpp/Work.md#choose-the-clock-that-answers-the-question) to decide whether the task can still do useful work after wake. Measure power separately.
