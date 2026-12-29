# Where would I spend 928 bytes?

[Research](README.md) · [Offline calculator](Board/costs.html) · [How to measure](../Idf/Performance.md)

I would spend them on two hot files if the recorder were using too much of my CPU budget. For a single setting at startup I would keep the clearer caller. These experiments used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, exceptions and RTTI off.

## Settings at startup

The [C implementation](Measure/main/reference.c) and C++ reader open a read-only namespace, distinguish absence from type mismatch, resolve a level and origin, and release the handle. The [client](Measure/main/client.cpp) required both to return an SDK status, so the C++ version converted its result back. [A file-backed SDK test](Measure/main/check.cpp) passed 263 paired cases with known answers including every stored byte.

| Target, `-Os` | C app | C++ app | Increase | Static DRAM in each |
| --- | ---: | ---: | ---: | ---: |
| C6 | 126,800 B | 126,880 B | 80 B | 9,938 B |
| S3 | 142,864 B | 142,912 B | 48 B | 14,219 B |

These are whole application images. Alignment and the result expected by the caller matter. Use `./Research/Measure/measure.sh linux` with ESP-IDF host support or pass `esp32c6` or `esp32s3` for the size comparison.

## Recorder

The [ring comparison](Measure/recorder/check.cpp) used 128 two-byte samples and 12 B of bookkeeping and padding per recorder. Both implementations occupied 268 B. Converting the richer poll result back to a number added 12 B of unlinked code on C6 and 4 B on S3, with a 16 B larger estimated poll frame on both. Neither estimate includes task or interrupt overhead.

## Timed on S3

A 16 MB XIAO ESP32-S3 Plus at 240 MHz ran three profiles with PSRAM off. The [harness](Board/main/batches.hpp) rotated order, discarded a warmup and kept USB logging outside the timed sections. Each figure is the median of 36 batch averages across three runs on one boot per profile. The recorder loop generated, buffered, drained and checked 24,576 samples. Each valid parser batch checked 12,800 fields.

| Profile and capture | App | Recorder per sample | Direct parser per field |
| --- | ---: | ---: | ---: |
| [Size](Board/results-size.txt) | 179,008 B | 321 ns | 702 ns |
| [Speed for two files](Board/results-selective.txt) | 179,936 B | 156 ns | 469 ns |
| [Speed throughout](Board/results-speed.txt) | 194,912 B | 168 ns | 488 ns |

The [selective build](Board/main/CMakeLists.txt) used `-O2` for the parser and recorder including their test loops, keeping `-Os` elsewhere. Changing the whole project added 15,904 B over the size build. Code placement and cache effects can affect even unchanged functions. Treat the nanoseconds as averages measured with a microsecond timer. No worst-case deadline follows from these batches.

Run `python3 -B Research/Board/analyze.py --runs 3 Research/Board/results-{size,selective,speed}.txt` in Bash to check the captures. With the SDK active, `./Research/Board/build.sh selective` builds without serial access. The firmware's PREPARE command writes test settings. Reserve it for a dedicated Plus. The [fixture](Board/main/main.cpp) checks its timer shutdown and heap after normal work. The recorded firmware identities belong to the original builds.

## Settings in physical flash

A complete warm saved-byte read in the size build took 137.37 µs through C, 151.77 µs via the SDK C++ handle and 137.16 µs through the lab’s result API. Reusing a handle brought those to 111.64, 111.75 and 112.17 µs. A startup setting rarely needs reading on every frame.

The [physical check](Board/main/storage.cpp) stored an integer under the byte key. The byte read reported a missing key and left the old value untouched. Looking up the actual type distinguished a mismatch. A committed byte of 173 survived a software restart. Interruption during an update needs a [separate test](Storage.md).

## The larger flash cost

In a separate [integer formatting build](Language.md#firmware-measurements), switching from `to_chars` to `format_to_n` added 362,784 B on C6 and 332,992 B on S3. Measure the incremental cost against the application’s existing dependencies.

## Warning cost

A C6 monitor measured 1,271,152 B. Changing the rule to require two fresh highs added 96 B. Adding the sequence internally brought that to 112 B. The full change with both published outputs added 432 B. All four used 162,223 B of static DIRAM. Two separate send functions each gained 64 B in the compiler’s stack estimates.

The [encoder test](Warning/format.cpp) forces wide counters and long uptimes. One fixture filled all 320 available bytes in the original buffer. The corresponding new case filled 365 of 384 bytes. Test exact fit and one byte too few whenever a wire format grows.
