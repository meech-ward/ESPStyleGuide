# C++ at the ESP-IDF boundary

[Guide index](Handbook.md) · [Portable C++](STYLE_GUIDE.md)

Use this page when you set up the SDK or connect a component to its first caller. For a running application, start with the decision you need to make.

| Decision | Reference | Working example |
| --- | --- | --- |
| Which SDK, flags and dependencies does this client need? | [Build](#know-the-build) · [Component requirements](#design-a-component-for-its-client) | [Settings client](ESPStorageLab/Examples/Settings/main/main.cpp) |
| Can I use a default, keep waiting or retry a read? | [Storage and drivers](Idf/Drivers.md) | [Recover after a failed STOP](Examples/Control/Wifi/Recovery/Nack.md) |
| Can I drop this item, pass this pointer or release this timer? | [Tasks, queues and callbacks](Idf/Tasks.md) | [Camera and microphone](Examples/SenseStream/results/README.md) |
| What survives a reconnect or a missing reply? | [Connections and delivery](Idf/Connections.md) | [One light, two controllers](Examples/ConnectedLight/README.md) |
| Who may read data, change an output or confirm a save? | [Peer identity and permissions](Idf/Security.md) | [Two links, one sign](Examples/ConnectedLight/Grants/README.md) |
| What will this change cost on the board? | [Performance and evidence](Idf/Performance.md) | [Add HTTPS to a sensor](Examples/Control/Wifi/Upload/README.md#mcu-cost) |

## Know the build

Use the [newest stable ESP-IDF](https://github.com/espressif/esp-idf/releases/latest) with its matching compiler and tools. Choose current stable component releases compatible with that SDK. Use a preview only for an identified feature the stable release lacks. Record the reason, scope and the stable release that will let us drop the exception.

Activate the SDK in your shell. Use the [activation steps for your installation](README.md#run-the-checks). Check the active version, then compare it with the current stable release online. Neither command installs updates.

```sh
idf.py --version
./check.sh latest
```

Record the exact version for each build. On an upgrade, read the [migration guides](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/migration-guides/index.html), use a fresh build directory and rerun the affected examples and cost comparisons. Keep older measurements with their original versions. See [workspace setup and checks](README.md#run-the-checks) for activation, prerequisites and targets.

Check the intended board and the binary headers separately from the running ELF digest. Our [S3 bench trial](Examples/Bench/README.md#device-evidence-14-december-2026) produced the same ELF digest for the 8 MB and 16 MB images. Their application headers and bootloaders differed. The [LoRa builds](Examples/LoRa/README.md#what-does-the-elf-hash-prove) reproduced this distinction. Match both images and the flash manifest to measured capacity before writing. A [clean C6 build](Examples/Composition/GrowingAnApp.md#rebuild-from-just-the-inputs) silently selected 2 MB when its target defaults were missing.

### The current build

On 21 December 2026 the stable release was [ESP-IDF 6.1.1](https://github.com/espressif/esp-idf/releases/tag/v6.1.1). Both ESP32-C6 and ESP32-S3 use Espressif GCC 15.2.0. Keep the SDK's [GNU C++26 and GNU C23 defaults](https://github.com/espressif/esp-idf/blob/v6.1.1/tools/cmake/build.cmake#L201-L210). Our examples leave exceptions and RTTI disabled. The [host target](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/cplusplus.html) selects a mode supported by the host compiler.

CMake `target_compile_features` declares **minimum** needs. The [recorder](ESPStateLab/README.md) relies on C++20 facilities. The [storage reader](ESPStorageLab/README.md) needs C++23 `std::expected`. Both build in C++26 mode. Inspect the last `-std=` flag for the actual source in `compile_commands.json`. Follow `@` response files for architecture, runtime and RTTI flags.

Check library support separately. [Feature tests](https://gcc.gnu.org/onlinedocs/libstdc++/manual/status.html) distinguish basic `__cpp_lib_expected >= 202202L` from chaining at `202211L`. Include `<expected>` or `<version>` and compile the operations you need on both targets. For example, both embedded compilers passed the [C++26 saturation checks](Research/Modern/check.cpp). Keep ordinary headers for shared code while the [module importer](Research/Language.md#modules) still needs its own `<vector>` include.

**Keep workarounds small.** Returning an array as `std::expected<Bytes, Failure>` triggered an Xtensa warning in the [LoRa readback](Examples/LoRa/README.md#why-fill-the-result-directly). The same source compiled on the C6. Filling a named success result directly kept warnings enabled on both. Retry [both forms](Examples/LoRa/Compiler/readback.cpp) when upgrading compilers. Keep ordinary value returns elsewhere.

## Design a component for its client

Start with the SDK's C and C++ APIs. Before adding a component, check its [exception requirements, resource use and failure behavior](Research/Language.md#native-sdk). Keep pure transformations and state transitions available to a host test.

Give callers a clear include such as `<brightness/load.hpp>`. Keep internal details out of the public include directory. In a C++ source file use `extern "C" void app_main()` for the IDF entry point.

Declare [component requirements](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/build-system.html) where they are used. Follow one include from the application to the SDK.

1. The [client](ESPStorageLab/Examples/Settings/main/CMakeLists.txt) uses `<brightness/load.hpp>` in its source. It declares `PRIV_REQUIRES brightness`.
2. Another public header in the [brightness component](ESPStorageLab/components/brightness/CMakeLists.txt), `<brightness/lookup.hpp>`, includes `nvs.h` to accept a borrowed handle. The component declares `REQUIRES nvs_flash`.
3. Build a separate consumer. A large app can mask a missing requirement. In this workspace `./check.sh esp32c6` and `./check.sh esp32s3` link the clients. The settings firmware keeps both operations linked but opens no storage at boot.

When an example imports a component from another directory, try a [build in a second location](Examples/Composition/README.md#move-the-application-and-rebuild). Compare the actual images as well as the flags and file sizes. Even with reproducible builds enabled, an error macro in an external component can embed the checkout path.

## Make a failed read distinguishable

Can the caller distinguish a saved zero, an absent setting and a failed read? [Choose the fallback and propagate the error](Idf/Drivers.md#make-a-failed-read-distinguishable) before changing the current value.

## Pending sensor data

Decide whether the caller is polling or waiting for a fresh result. [Check both the deadline and the next request](Idf/Drivers.md#pending-sensor-data), including a failure during cleanup.

## Handoff between contexts

Name the producer and each consumer. [Choose a queue or notification](Idf/Tasks.md#handoff-between-contexts) by asking what may be replaced and who owns the data after a failed send.

## Callbacks and lifetime

Identify the last possible use of a borrowed argument. [Stop delivery and account for running callbacks](Idf/Tasks.md#callbacks-and-lifetime) before freeing it.

## Reconnecting a consumer

Which value, record or command can still be used? [Restore service and reconcile work](Idf/Connections.md#reconnecting-a-consumer) before resuming.

### When several connections share a feature

Choose who assigns a reading's sequence or authorizes an output change. [Check competing writers and slow readers](Idf/Connections.md#when-several-connections-share-a-feature) separately.

### Measure delay at the owner and at the caller

A successful reply can arrive after an output expires. [Compare accepted writes on the device with round trips at the peer](Idf/Connections.md#measure-delay-at-the-owner-and-at-the-caller).

## Reusing an HTTP client

[Recover after an unread response](Idf/Connections.md#reusing-an-http-client) before issuing another request. For writes, [check whether the server might already have stored the value](Idf/Connections.md#when-a-write-has-no-usable-reply).

## Measure the workload

[Compare equivalent operations](Idf/Performance.md#measure-the-workload), from image size and queue storage through stack margin and worst observed stalls.

## Evidence before adoption

[Choose a check that can establish the claim](Idf/Performance.md#evidence-before-adoption). Keep the build identity and failed runs with the results.
