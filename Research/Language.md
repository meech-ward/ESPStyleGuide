# Which C++ conveniences survive a real caller?

[Research](README.md) · [C++ decisions](../STYLE_GUIDE.md) · [Target costs](Performance.md)

The reference runs used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, exceptions and RTTI off. The host tests have their own compiler. Check both paths when adopting a library feature.

## Modules

The [control](Modules/control.cppm) kept its vector private. The [probe](Modules/probe.cppm) exported a vector alias. Both interfaces compiled for C6 and S3. The [importer](Modules/probe.cpp) only worked with the alias when it included `<vector>` itself. Without that include, GCC failed in placement new and iterator comparison while the caller used `push_back` and `front`.

Run `./Research/Modules/check.sh` with both SDK cross-compilers, Ninja 1.11+ and CMake 3.30+. The probe uses standalone CMake module scanning and stops at object files. ESP-IDF component integration, linking, header units and `import std;` are separate questions. I keep ordinary headers for shared firmware.

## Layout

In one Ninja 1.13.2 host build with Apple Clang 21, a settings client and test both included an inline lookup. A comment edit to the definition rebuilt both objects. With a separate implementation file, the same edit rebuilt only that file. Both layouts relinked and passed the same seven cases. A signature change can still rebuild both clients. Split when changing an implementation independently matters. This test measured the rebuild set, leaving wall time and device runtime open.

## Command comparison

A bare error code can construct a successful `std::expected`. The [two conversion checks](Modern/conversions.cpp) show how 0x1103 can become a valid brightness of 3 even after an implicit conversion has been ruled out. Require both the level and its origin. Propagate errors through `std::unexpected`.

To see where a command belongs, change the result type of its caller. With the same settings read and logger as external calls, we summed the unlinked object’s text sections at `-Os`.

| Caller | C6 status / expected | S3 status / expected |
| --- | ---: | ---: |
| Forwards SDK status | 48 / 80 B | 38 / 68 B |
| Forwards expected | 76 / 68 B | 66 / 62 B |
| Logs a failure | 64 / 92 B | 45 / 70 B |

Matching the caller saved code in both forwarding examples. Check the final linked application separately.

## Firmware measurements

Four [percentage parsers](Modern/firmware/main/brightness.hpp) read the same volatile input and write the same level or error. Each row below is a full application image with size optimization.

| Implementation | C6 | S3 |
| --- | ---: | ---: |
| Status and output | 115,984 B | 133,056 B |
| Convert once to expected | 116,016 B | 133,072 B |
| Intermediate expected with guard | 116,128 B | 133,184 B |
| Chain with `and_then` and `transform` | 116,160 B | 133,216 B |

The direct conversion cost 32 B on C6 and 16 B on S3. On the separate integer formatting workload, `to_chars` produced 116,352 B and 133,424 B. The `snprintf` totals were 116,096 B and 133,136 B. The `format_to_n` totals grew to 479,136 B and 466,416 B. Existing formatter dependencies can change the incremental cost. [Check the actual S3 timings](Performance.md#timed-on-s3) before optimizing a frequent parser.

## Reproduce

From the repository root, run `./Research/Modern/check.sh` for the [host checks](Modern/check.cpp). With both toolchains activated, run the following commands. These build firmware and compile the feature tests using the recorded component arguments, without flashing a device.

```sh
./Research/Modern/measure.sh esp32c6
./Research/Modern/measure.sh esp32s3
python3 Research/Modern/probe.py
```

## Native SDK

The SDK’s C++ [NVS handle](https://github.com/espressif/esp-idf/blob/v6.1.1/components/nvs_flash/include/nvs_handle.hpp) works with exceptions off. Pass an error output when opening, then check setters and commit separately. [The compile probe](Native/probe.cpp) shows why a stored byte needs `std::uint8_t{64}`. A plain 64 selects a signed 32-bit item. A missing-byte result can conceal a key of the wrong type, so hold writers outside a read and its follow-up type check. [The board test](Performance.md#settings-in-physical-flash) exercises that distinction.
