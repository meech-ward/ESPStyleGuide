# Reading a saved brightness

**Did the user save 64, or is 64 the default?** Startup uses the same LED level in both cases. A settings screen needs to tell them apart. Each of the [two example clients](Examples/Settings/main/main.cpp) calls [`brightness::load`](components/brightness/include/brightness/load.hpp) once, independently.

| Stored setting | Startup, initially at 25 | Settings diagnostic |
| --- | --- | --- |
| Missing namespace or key | Set 64 | 64 (default) |
| Saved 64 | Set 64 | 64 (saved) |
| Saved 0 | Switch off | 0 (saved) |
| Saved 255 | Set 255 | 255 (saved) |
| Wrong type or failed open, read or type check | Keep 25 and return the error | Show the error code |

## What the caller decides

Include `<brightness/load.hpp>` and pass the fallback. The result is `std::expected<brightness::Level, esp_err_t>`. A `Level` needs both a byte and a source, so a bare SDK error code cannot construct a successful result.

```cpp
[[nodiscard]] esp_err_t restore_brightness(Led& led) {
    const auto level = brightness::load(default_brightness);
    if (!level) {
        return level.error();
    }
    led.brightness = level->value;
    return ESP_OK;
}
```

The diagnostic checks for failure first, then uses `level->source == brightness::Source::saved` to label the byte. If startup and diagnostics need the same observation, pass the successful `Level` to both.

## Ownership and first boot

The application initializes NVS and decides how to handle any initialization failure. [`load`](components/brightness/lookup.cpp) opens the `display` namespace read-only on the default partition, reads `brightness` and closes the handle before returning. A blank device may have no namespace yet. In that case `nvs_open` returns `ESP_ERR_NVS_NOT_FOUND` and `load` immediately returns the fallback. It never creates a namespace, writes a default or erases storage. Other open errors reach the caller.

Already holding an open namespace? [`brightness::lookup(handle)`](components/brightness/include/brightness/lookup.hpp) borrows it without reopening or closing it. This avoids the [handle allocations](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_api.cpp#L311-L321) that [opening a namespace](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_partition_manager.cpp#L205-L216) entails. Its `std::expected<std::optional<std::uint8_t>, esp_err_t>` preserves absence for callers that choose their own policy. The public handle type keeps `nvs_flash` a public component dependency.

Call either operation from a task that can wait for NVS. Keep the partition, handle and setting stable until the call completes. Use a single owner or serialize writes across the entire operation. The SDK locks [the read](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_api.cpp#L533-L543) and [the type check](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_api.cpp#L347-L365) separately.

## Why a miss needs a second check

ESP-IDF 6.1.1 [returns the same error for a missing key and a key with the wrong type](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/host_test/nvs_host_test/main/test_nvs.cpp#L4623-L4627). Both entry points share this read logic.

1. Read the byte with `nvs_get_u8`. A saved byte takes one read. Propagate any error except `ESP_ERR_NVS_NOT_FOUND`.
2. On that particular error, call [`nvs_find_key`](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/include/nvs.h#L567-L583). A second miss means absent. Propagate any other probe failure.
3. If the key exists with another type, return `ESP_ERR_NVS_TYPE_MISMATCH`. If it now reports a byte, the two calls disagree. Return `ESP_ERR_INVALID_STATE` and leave the LED alone.

These checks preserve the errors that NVS exposes. The [6.1.1 storage search](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/src/nvs_storage.cpp#L257-L271) can also hide lower-level errors behind a miss.

## Check the behavior

Run from this directory with a host compiler with C++26 mode and standard library that provide `std::expected`.

```sh
./check.sh
```

[The host test](Tests/Lookup.cpp) links the client and component to NVS stand-ins. Twelve cases check both APIs where applicable, the [output of both clients](Tests/Settings.txt) and the exact sequence of opens, reads, type checks and closes. The direct load test uses a fallback of 37 to catch a hard-coded 64. The LED is an in-memory value. The tests run with debug and release flags.

## Check the SDK build

For the [SDK host checks](../Research/Performance.md#settings-at-startup), run `../Research/Measure/measure.sh linux` with ESP-IDF active. This compares both readers against expected outcomes using emulated NVS. The [ESP32-S3 board tests](../Research/Performance.md#timed-on-s3) repeat the critical cases in flash and compare the C API, ESP-IDF’s built-in C++ handle and this component.

Add `components/brightness` to `EXTRA_COMPONENT_DIRS` and declare `PRIV_REQUIRES brightness` as in [Settings](Examples/Settings/main/CMakeLists.txt). Activate the [current stable SDK](../README.md#run-the-checks) and build either target. These examples were checked on ESP-IDF 6.1.1. The CMake C++23 minimum for `std::expected` still allows the SDK’s GNU C++26 default.

```sh
./build.sh esp32c6
./build.sh esp32s3
```

The linker retains `preview_startup` and `show_brightness` so the build checks both paths. The boot entry point only prints a message. Both commands build under `.build/` without flashing a device.
