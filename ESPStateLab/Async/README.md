# What does a suspended retry cost?

Keep the [explicit state machine](main/direct.cpp) for this small reconnect policy. Its eight bytes contain everything needed for the next decision. The [coroutine](main/suspended.cpp) puts the whole retry loop in one place. It also needs a promise, a frame owner, a failure path for starting the job and a rule for destroying it. That trade can change for a longer sequence of distinct waits.

## What the caller owns

A single task calls `start(run)`, then dispatches the returned [action](main/retry.hpp). A failure on attempt one requests a 250 ms timer, a second failure requests 500 ms and a third failure ends the run. Every submission carries a **copy** of its action. The task passes that copy back to `complete(request, connected)` for a connection result or `complete(request, false)` for a timer. An empty optional means ignore this completion. The action includes both the attempt and the kind of wait.

Use a fresh run number on every start, including after replacing the owner. Never recycle a number while an old completion can still arrive. The caller must drain old events before reusing a generation on wraparound. Starting again cancels the previous run even if creating the new coroutine fails. The caller then receives `no_memory` and can try again.

Only the task has the handle. The coroutine suspends at each `co_yield`, and stays suspended after `co_return` until the owner copies the result and destroys the frame. Cancellation destroys the frame immediately. A real adapter must separately stop the radio or timer as needed and keep the queue and callback context alive through final use. This experiment assumes ordered delivery to one task and no concurrent resume or destruction.

## Measurements on 14 December 2026

ESP-IDF 6.1.1, Espressif GCC 15.2.0 (`esp-15.2.0_20251204`), GNU C++26, `-Os`, exceptions and RTTI disabled. [Object inspection](measure.py) sums the implementation's text, literals and read-only data before linking. The S3 coroutine includes 44 literal bytes. The totals exclude the test allocator, SDK, caller and link-time changes. The owner size comes from DWARF and the requested frame size from the GCC optimized dump. Heap bookkeeping, alignment and call stacks can require more RAM.

| Target | Implementation | Object code and constants | Owner | Frame requested per run |
| --- | --- | ---: | ---: | ---: |
| ESP32-C6 | Direct | 178 B | 8 B | 0 B |
| ESP32-C6 | Coroutine | 642 B | 4 B | 60 B |
| ESP32-S3 | Direct | 168 B | 8 B | 0 B |
| ESP32-S3 | Coroutine | 577 B | 4 B | 60 B |

The [lifetime tests](main/checks.cpp) cancel at each of the five waits and deliver late events both before and after restart. They also exercise duplicate events, successful attempts 1–3, exhaustion, destruction during backoff, replacement and recovery after a refused allocation. Clang 21 on arm64 passed AddressSanitizer and UndefinedBehaviorSanitizer together, then `-Os -DNDEBUG`. Its frame request was 56 B. Both host runs made 18 successful allocations, freed all 18 and kept at most one frame live. Two deliberate changes to temporary host copies failed the tests as expected. One accepted an old completion by comparing only the kind of wait. The other stopped after two attempts.

The [firmware](main/main.cpp) runs those tests before each timed batch. Each implementation then runs 4,096 cycles with immediate synthetic completions, succeeding on the third attempt. The direct path runs first. Timing includes the coroutine's instrumented `malloc` and `free`. Each passing batch checks 4,114 allocations and frees, one frame at peak and heap integrity. The recorded times cover CPU work in this harness. They exclude the scheduled 750 ms of backoff, a radio, the delivery queue and any actual connection delay.

| Board | Batches | Direct µs/cycle | Coroutine µs/cycle |
| --- | ---: | ---: | ---: |
| [XIAO C6](c6.txt) | 9 | 2.39 | 13.17 |
| [XIAO S3 Sense](sense.txt) | 10 | 2.66 | 15.99 |

These are medians of the batch averages. Each board reported the same integer totals across its own batches. Each capture drops an incomplete USB prefix from before the console opened. The C6 capture starts at batch 13 and the Sense at batch 3. Use these measurements to compare this workload. They do not establish a worst-case latency or a universal cost for a coroutine. A fixed storage allocator or a compiler that elides the allocation would change the comparison.

## Reproduce

From `ESPStateLab/Async`, run the host tests and replay the saved device rows.

```sh
./check.sh
python3 replay.py esp32c6 c6.txt
python3 replay.py esp32s3 sense.txt
```

From the workspace root, activate the SDK and build. Both builds use DIO, 40 MHz and native USB serial. The C6 expects 4 MB and the Sense S3 expects 8 MB. During setup the S3 ELF digest stayed the same after moving from a 4 MB build to an 8 MB build. Check the application and bootloader headers with the bench runner before flashing.

```sh
# Activate your ESP-IDF environment first.
cd ESPStateLab/Async
./check.sh esp32c6
./check.sh esp32s3
```

For a fresh run, use the [bench runner](../../Examples/Bench/README.md) to flash only a matched board. The firmware prints a self-contained row every two seconds. For a C6, with the bench host and verified board ID already selected, run the following from the lab directory.

```sh
runner=../../Examples/Bench/bench.py
build=.build/esp32c6
python3 "$runner" --host "$USB_HOST" --profile c6 --id "$C6_ID" flash "$build"
python3 "$runner" --host "$USB_HOST" --profile c6 --id "$C6_ID" console --seconds 12 > .build/c6.txt
python3 replay.py esp32c6 .build/c6.txt --elf "$build/retry.elf"
```

For Sense use profile `sense`, its own ID and `esp32s3`. Replay requires at least three complete consecutive rows and checks identity, workload, frame size, balanced frees and the heap result. Recapture a stream that starts mid-line. Recheck the expected sizes and SDK in the replay script when changing compilers.
