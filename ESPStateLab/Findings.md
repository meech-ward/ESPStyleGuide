# When does a recording become incomplete?

**14 December 2026** · [Contract and caller](README.md) · [Implementation](components/recording/include/recording/recorder.hpp)

One extra offer changes the answer. Ending exactly at capacity preserves all the readings. Once an offer fails, making room and accepting later readings would hide a gap. This experiment keeps the accepted prefix and records the first loss as a terminal outcome. It also leaves the other recorder free to finish normally.

## Checks

| Evidence | Scope |
| --- | --- |
| [Host histories](Tests/Recorder.cpp) | All 65,536 length-eight histories made from offering zero, offering one, polling and finishing, at each capacity 1, 2 and 3. Each run drains the remaining prefix and checks the final status twice. |
| [Host client](Tests/Host.cpp) | Invokes the same `app_main` used by the board project. The script compares every line against [expected output](Tests/Meter.txt), including the repeated 60 and both terminal outcomes. |
| [ESP-IDF client](Examples/Meter/CMakeLists.txt) | The standalone project resolves the header-only component, compiles and links for ESP32-C6 and ESP32-S3. The example uses a simulated burst. |
| [Target layout](Tests/Footprint.cpp) | Reads object symbol sizes for the target ABI. Each recorder includes its slots, indices, state and any padding. |

Apple Clang 21 passed 196,608 histories in each C++26 configuration, `-O0` and `-O2 -DNDEBUG`. The [footprint probe](footprint.sh) used ESP-IDF 6.1.1’s generated target flags with Espressif GCC 15.2.0 and GNU C++26. The final language option for both Meter clients was also `-std=gnu++26`.

All four object sizes matched the 13 December measurements on ESP-IDF 5.5.1 with Espressif GCC 14.2.0, GNU C++23, CMake 4.1.1 and Ninja 1.13.2. That run used C++20 on the host.

## What an extra reader costs

| Object | ESP32-C6 | ESP32-S3 |
| --- | ---: | ---: |
| One reading | 2 B | 2 B |
| Two slots | 16 B | 16 B |
| Three slots | 20 B | 20 B |
| 32 slots | 76 B | 76 B |

The two example recorders occupy 36 bytes together on these targets. This is the sum of their object sizes. It excludes stack frames, the meter, logging, any input queue and task overhead. The measurements say nothing about sustained throughput. Choose capacity from a real burst and a measured delay before the reader runs.

## What I would keep

Keep the different outcomes visible to the caller. Leave capacity and recovery to the use case. A recorder that stores complete segments can reject the partial segment. A graph that tolerates holes might prefer sequence numbers and a gap marker. A durable producer might replay from the last committed position.

The experiment uses one owner and explicit fan-out. It does not test scheduling, simultaneous calls, flash durability, real sensors or a radio. Before adding a reusable subscription API, try a real source that can lose data upstream and decide how its consumer learns about that loss.
