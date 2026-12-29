# Does releasing an entry take a scheduler tick?

[Room Monitor](../Delivery/README.md#while-the-recorder-caught-up) reported a median release time of 6.394 ms. The [isolated comparison](../Comparison/README.md#same-workload) averaged 0.879 ms. The applications differ in workload and statistics. This experiment changes the spacing and order of partition calls on a single C6, with the radios idle.

## Results from the 4 MB XIAO C6

A single change in call order reproduced the long wait. **All 24 paced releases called `vTaskDelay(1)`, while none of the 24 immediate releases did.** This is the same application, partition, record format and sector. The timer around release excludes the four-tick setup pause.

| Operation | Calls with a delay | Median elapsed | Median inside delay | Median outside delay | Maximum elapsed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Save after idle | 0 / 24 | 352 µs | 0 µs | 352 µs | 359 µs |
| Read first, then save | 24 / 24 | 6,516.5 µs | 6,161 µs | 355 µs | 10,267 µs |
| Release immediately after saving | 0 / 24 | 355.5 µs | 0 µs | 355.5 µs | 365 µs |
| Release after idle | 24 / 24 | 6,449 µs | 6,090 µs | 359 µs | 10,199 µs |

Compute time outside the delay for each call before taking its median. The preceding 64-byte read is outside the save timer. It was enough to change which saves delayed. For the paced releases, waiting an extra 0, 2.5, 5 or 7.5 ms before starting the operation changed median time **inside** the delay from 9.840 to 7.340, 4.840 and 2.340 ms respectively. Six releases contributed at each offset.

The result helps explain why the tight loop and occasional releases have such different costs. It does not prove which instructions delayed the earlier monitor. Instrument the actual owner before changing the record format. Budget for a tick in this configuration and keep flash work out of time-sensitive callbacks. Adding an extra read to a benchmark can itself change the timing being measured.

[All 48 pairs](results/capture.txt) · [Per-offset summary](results/expected.json) · [Firmware identity](results/images.txt). The fixture programmed 2,880 bytes without an erase during the measured interval. A separate [sector-rotation trial](../Rotation/README.md) covers longer pauses. Replay the fixture from this directory with `python3 -B report.py results/capture.txt --elf "$(sed -n 's/^  ELF sha256=//p' results/images.txt)" --check results/expected.json`.

## Why look at a delay?

ESP-IDF 6.1.1's [flash write path](https://github.com/espressif/esp-idf/blob/v6.1.1/components/spi_flash/esp_flash_api.c#L1161-L1167) checks whether the flash driver should yield. The [OS hook](https://github.com/espressif/esp-idf/blob/v6.1.1/components/spi_flash/spi_flash_os_func_app.c#L563-L586) considers both time since the last release of the bus and elapsed time since a previous yield. A read just before a write can change that decision. In this build [the delay](https://github.com/espressif/esp-idf/blob/v6.1.1/components/spi_flash/spi_flash_os_func_app.c#L339-L350) requests one tick at 100 Hz. The elapsed wait depends on where it begins within a tick.

[The ring](../FlashRing/flash_ring.cpp) starts an ordinary save by programming the payload. A release reads the head and its marker before programming the retirement words. The [fixture](main/main.cpp) times exactly those public methods. It changes each of these conditions separately.

- Before every save, wait four ticks. In half the runs, read 64 bytes from the same partition immediately before starting the timer.
- Release either immediately after saving or after another four-tick wait.
- Repeat all four combinations three times at each of four small phase offsets after waking. Rotate the order. Keep all 48 pairs in one sector. Hold the results in memory until the block ends.

A test-only linker wrapper times calls to `vTaskDelay` made inside each operation on the calling task. It calls the real function with the original argument. The wrapper adds instrumentation overhead. Time outside the delay can still include preemption and driver waits. The original integrated capture had no wrapper, so it cannot identify the cause of an individual slow release. Keep the SDK's scheduling protections in place.

## Run on a dedicated C6

This writes synthetic data. Verify the exact board and [confirm the outbox is empty](../Snapshot/README.md) before changing images. Use a blank or drained FlashRing. The fixture refuses outstanding work, aligns to a fresh sector and retires all its own samples. On interruption, preserve the queue before retrying.

From the workspace root, set `USB_HOST` and `C6_ID` using the [bench guide](../../Bench/README.md). Check that the compiled flash yield function calls `__wrap_vTaskDelay`.

```sh
# Activate your ESP-IDF environment first.
lab=Examples/OfflineStorage/Pacing
"$lab/build.sh"
build="$lab/.build/esp32c6"
riscv32-esp-elf-objdump -d "$build/ring_pacing.elf" | grep -A17 '<spi_flash_os_yield>:'
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" flash "$build"
```

Save the exact digest after `FLASH verified elf=` as `ELF`. From a private scratch directory or with private output paths, keep only the `PACE` rows. Check the image before sending the one-shot command.

```sh
set -eo pipefail
capture=$(mktemp -d)
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --reset --seconds 20 --until '^PACE ready ' | grep -Fx "PACE ready elf=$ELF" > "$capture/log"
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --send MEASURE --seconds 30 --until '^PACE (done |fault=)' | grep '^PACE ' >> "$capture/log"
python3 -B "$lab/report.py" "$capture/log" --elf "$ELF" > "$capture/report.json"
python3 -B "$lab/report.py" "$capture/log" --elf "$ELF" --check "$capture/report.json"
```

Each tuple contains total microseconds, microseconds in the delay, number of delay calls and total requested ticks. [Replay](report.py) checks completeness, group assignment, timing consistency, the build and final counters. The [host tests](test_report.py) allow a different observed answer and reject inconsistent evidence.
