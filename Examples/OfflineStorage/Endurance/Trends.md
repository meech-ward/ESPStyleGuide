# Does free heap recover after the radio rejoins?

A single allocation during a reconnect can lower the [sampler’s running minimum](../../RoomMonitor/main/main.cpp) for the rest of the boot. To see how much memory is free during ordinary work, compare repeated [station replies](../../components/bench_wifi/bench_wifi.cpp) at the same point in the upload cycle. Both observations come from the **sensor C6**.

## What changed after six hours?

The [twelve-hour C6 run](README.md#twelve-hours-on-the-bench) returned all 678 scheduled station replies. Fifteen were at or before recovery in their respective hours. None crossed a monitored event. Of 663 remaining observations, 648 formed **324 minute pairs**. The later value was lower in 147 pairs. Eight earlier and seven later observations had no matching minute.

| Hours | Matched minutes | Later lower | Median change | Range in bytes |
| --- | ---: | ---: | ---: | ---: |
| 1 and 7 | 43 | 21 | 0 B | −3,908 to +3,520 |
| 2 and 8 | 56 | 25 | 0 B | −4,116 to +3,536 |
| 3 and 9 | 56 | 39 | −14 B | −3,528 to +4,388 |
| 4 and 10 | 57 | 22 | +4 B | −4,324 to +3,668 |
| 5 and 11 | 56 | 25 | 0 B | −4,284 to +4,356 |
| 6 and 12 | 56 | 15 | +4 B | −4,064 to +4,268 |

The internal minimum fell from 235,120 bytes at the first reading to 184,392 by the end of hour one. It fell another 96 bytes in hour eleven. Meanwhile the six paired medians stayed within 14 bytes of zero despite individual differences of several KiB. We saw no sustained decline at this sampling point. The same evidence cannot rule out a slow leak or fragmentation.

[Compare the hourly observations](explore.html) · [Recomputed pairs](results/trends.json)

## Replay a completed trial

Run from the repository root with Python 3.9 or later on Linux or macOS. Use the [six-file archive and original summary](README.md#compare-the-three-observers). Save the supplementary report separately.

```sh
lab=Examples/OfflineStorage/Endurance
python3 -B "$lab/trial.py" "$lab/results/trial.zip" --check "$lab/results/expected.json"
python3 -B "$lab/trends.py" "$lab/results/trial.zip" --check "$lab/results/trends.json"
```

The [analysis](trends.py) runs all three observer checks and replays the [USB driver’s scheduling decisions](run.py) offline. The first command above also checks the recorded identities and digests against the original report. The trends file contains aggregate measurements only.

## Read one hour

Hours start at the first conversion. The driver requests `STATUS` after an empty release covering the latest conversion, at least 60 seconds of conversion time after its previous request. During a long hold there may be no eligible polls for ten minutes.

Each scheduled poll counts once. Add the following four counts to recover `expected` for that hour.

| Count | Meaning |
| --- | --- |
| `missing` | No matching reply in the USB log |
| `crossed` | A conversion, store operation, Wi-Fi loss or lease appeared between the triggering release and the reply |
| `through_recovery` | Other replies up to and including the first empty release after the planned outage |
| `free_bytes.n` | Remaining replies, all on later conversions in that hour |

`free_bytes` summarizes current free heap from `esp_get_free_heap_size()`. A null summary means there were no eligible values. `last_internal_minimum_bytes` is the last sampler observation in the hour of the running minimum for `MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT`. That minimum spans the boot. The two counters have different selection rules. Avoid subtracting one from the other.

## Compare corresponding hours

The outage schedule repeats after six hours. Pair hours 1 and 7 for the long holds, then 2 and 8 through 6 and 12 for the short disconnects. Within each pair match the **minute of the triggering conversion** in each hour. A reply carries no timestamp or request ID. USB order provides the association. A delayed reply could still be ambiguous.

Subtract earlier free bytes from later free bytes within each shared minute. Inspect `change_bytes.n`, `earlier_only` and `later_only` first. Reply timing can drift across a minute boundary, leaving a slot unmatched. A null change means there were no shared minutes. In the [synthetic test](test_trends.py), hour 3 misses four replies. The remaining 54 matches are all 600 bytes lower six hours later. Pairing by row number would shift the comparison.

Check how often the later value was `lower`, how the median changed and whether the minimum reflects an isolated dip. Repeated declines across hours warrant a closer look at allocations during recovery. One run cannot diagnose a leak or bound the largest allocation. Radio traffic, other tasks and unscheduled disconnects can still vary within these windows.
