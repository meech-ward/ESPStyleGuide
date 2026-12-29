# What was on flash when the C6 restarted?

The [host simulator](../FlashRing/README.md#failure-checks-and-limits) chooses exactly where a write tears. This fixture has a different job. A Linux USB host asks a 4 MB XIAO ESP32-C6 to rotate to the next sector and then resets the chip. On reboot the [firmware](main/main.cpp) inspects the two sector headers **before recovery**, opens the normal ring and checks each pending value in order.

## Three separate observations

- **Initial repair** is deliberate. On a verified blank partition the [fixture](main/trial.hpp) writes only a fragment of the first identity. Opening the ring must program four bytes and erase nothing. It fills the whole medium, compares and retires the first 63 sectors and keeps sector 64 pending. The next append must recycle sector one.
- **Reset timing** uses 20 requested delays from 0 to 110 ms, then the same delays in reverse. Elapsed time starts when the host write returns and ends just before requesting the USB reset. USB buffers, Linux scheduling and the chip's response affect the actual interval. A short delay can even prevent reception of the command. A missing reply cannot establish a torn write.
- **Recovery** must return the same 63 pending values, plus the 64th if it committed. For every value the firmware compares the complete sample before acknowledging its original identity. A partly written body can burn a slot. Before each new attempt the fixture skips any used slot, aligns the writer and leaves another full sector pending. The final check leaves an empty ring.

| Observed state | Header evidence on restart |
| --- | --- |
| `before` | No reclaim intent visible |
| `intent` | Intent visible, latch still erased |
| `reclaim` | Reclaim authorized, successor has a nonblank prefix without the complete new identity |
| `erased` | Reclaim authorized, first 28 bytes of successor blank |
| `installed` | Successor identity valid, predecessor still needs its final bit. Open must program four bytes |
| `finished` | Handoff closed. The first new slot may be empty, torn or committed |

These names describe retained bytes. A blank header cannot establish that all 4,096 bytes erased, or that the erase had returned. A reset keeps the flash powered. Even a perfect sweep leaves sudden supply loss and unstable cells untested.

## What survived 40 resets

On the [4 MB C6 image](results/images.txt) every turn recovered and compared all 63 previously pending samples. Eight turns also committed the new one. That gives **2,528 complete value comparisons** and a final depth of zero. The slowest open took 149.034 ms. Initial repair used four programmed bytes and no erase. It was a separate, deliberately constructed case.

| Header state | Turns | New samples recovered |
| --- | ---: | ---: |
| `before` | 8 | 0 |
| `erased` | 24 | 0 |
| `finished` | 8 | 8 |

Check the [USB rows](results/capture.txt) against the [per-turn replay](results/expected.json). Delays through 4 ms gave `before`. Every tested delay from 10 through 52 ms gave `erased`. From 60 ms up every attempt finished. At **both 53 and 55 ms** the two passes gave different outcomes. At 53 ms just 36 µs separated the two measured host intervals. A host timer cannot tell an application whether to retry a write. Read the persisted identity. Keep the simulator for `intent`, `reclaim` and `installed`, which this sweep missed.

### When the USB port disappears

Three earlier attempts ended in a USB error before a full sweep. With the usual 180 ms reset pulse the first failed at startup and the next at the first timed reset. With a 20 ms pulse another reached turn 13 before the port disappeared again. We checked the first blank outbox, then preserved and inspected the two interrupted snapshots. The latter held 63 and 64 pending samples respectively. The fixture verified them and retired them before the next blank setup. These attempts are excluded from the 40.

The completed run waited 250 ms after opening USB, requested a 20 ms RTS pulse and allowed 350 ms of quiet before each `GO`. These pauses sit outside the measured interval. Both pulse lengths had worked on an idle board. The run establishes a repeatable procedure to try on this hub, without identifying the cause of the USB failures.

## Run the checks

From the workspace root, use a host C++26 compiler and Python 3.9 or newer. The C++ test exercises 80 simulated turns across all six states, including a half-written payload. The Python tests use a fake USB port and clock.

```sh
Examples/OfflineStorage/Restart/check.sh
SANITIZE=1 Examples/OfflineStorage/Restart/check.sh
lab=Examples/OfflineStorage/Restart
python3 -B -m unittest discover -s "$lab"
elf=$(sed -n 's/^  ELF sha256=//p' "$lab/results/images.txt")
python3 -B "$lab/report.py" "$lab/results/capture.txt" --elf "$elf" --check "$lab/results/expected.json"
```

## Repeat on a dedicated board

**This replaces the application and needs a blank test outbox.** Preserve any outstanding work first using [the snapshot and clear procedure](../Snapshot/README.md). Confirm the physical sensor C6 and leave the SCD40 idle. This experiment uses only USB and flash. Do not run a serial monitor at the same time.

```sh
# Activate your ESP-IDF environment first.
Examples/OfflineStorage/Restart/build.sh
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    flash Examples/OfflineStorage/Restart/.build/esp32c6
```

Use the verified `FLASH verified elf=` digest for `ELF`. On the [Linux USB host](../../Bench/README.md) put [capture.py](capture.py), [report.py](report.py), [run.py](../Endurance/run.py) and [bench.py](../../Bench/bench.py) together in a private directory. Run in its bench Python environment with an unused log name.

```sh
python3 -Bu capture.py --id "$C6_ID" --elf "$ELF" --log turns.txt > report.json
python3 -B report.py turns.txt --elf "$ELF" --check report.json
```

Allow the complete sweep to finish. On interruption preserve the partial log and [read the outbox](../Snapshot/README.md). Never infer an empty outbox from a timeout. The host checks USB reset causes and the firmware identity after each restart. It records selected observations and checks for buffered faults before resetting. A later message can still be lost. The replay checks order, counts, identities and the recorded digest. It cannot independently reconstruct the firmware's value comparisons.
