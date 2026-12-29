# What does it cost to keep a reading across reset?

**Use the flash ring for this monitor’s persistent queue.** Both flash implementations recovered every pending sample. On the same 512 arrivals and releases, the ring programmed 30,912 bytes and erased eight sectors. The file queue programmed 992,400 bytes and erased 486. Keep RAM for callers that can lose pending work at reset.

## Replay without hardware

From the workspace root, run the [offline report](report.py) and [its tests](test_report.py) with Python 3.9 or later. Add `--json` to see each phase.

```sh
python3 -B Examples/OfflineStorage/Comparison/report.py
python3 -B Examples/OfflineStorage/Comparison/report.py Examples/OfflineStorage/Comparison/retest
python3 -B Examples/OfflineStorage/Comparison/test_report.py
```

The [firmware](main/main.cpp) compares every retrieved value and original identity. USB records its verdicts and aggregate timings. The report checks the two runs per backend against the [image manifest](results/images.json), including restart depth, counts, timing bounds and flash activity. The second command uses the [updated manifest](retest/images.json).

**A fresh run can establish consistency.** Its aggregates cannot reconstruct individual timings, prove which board ran or identify the cause of reset. For example, several different peaks fit the same total. **To verify a copy of these recordings**, run `python3 -B Examples/OfflineStorage/Comparison/report.py --recorded "$copy"`. The manifest selects one complete set of four digests. This catches a mix of the two captures even for the identical RAM image. Both [original](results) and [updated](retest) directories require their own recorded set automatically.

## One C6, three images

On 22 December 2026 the [4 MB XIAO ESP32-C6](../../Hardware.md#room-monitor-on-three-boards) ran on USB power from the Deck. The SCD40 on D4/D5 was idle. Each build used ESP-IDF 6.1.1, size optimization and the [same partition table](partitions.csv). Both persistent stores had 256 KiB. The synthetic producer assigned timestamps five seconds apart but ran in a tight loop, yielding one tick every 16 iterations.

| USB log | App bytes | Static DIRAM bytes | Store object bytes | Recovered / pending | Open after reset |
| --- | ---: | ---: | ---: | ---: | ---: |
| [RAM](results/ram.txt) | 136,272 | 48,872 | 5,128 | 0 / 128 | 4 µs |
| [LittleFS](results/littlefs.txt) | 162,832 | 47,252 | 1,040 | 3,840 / 3,840 | 1,290,500 µs |
| [Flash ring](results/flash.txt) | 142,096 | 45,786 | 48 | 3,969 / 3,969 | 280,711 µs |

The store object is already included in static DIRAM. The minimum free main task stack reported across both runs was 7,520 bytes for RAM, 6,468 for LittleFS and 7,300 for the ring, from an 8,192-byte budget. [RAM](../Ram/ram.hpp) holds 128 copies of the 40-byte in-memory sample. Both persistent stores use the same [48-byte encoding](../Common/storage.hpp). The ring added 5,824 app bytes over RAM while using 3,086 fewer static DIRAM bytes. These sizes belong to the comparison firmware. A networked application may already link some of the code.

### Same workload

Append 512 records. Starting at 97, release the oldest after each append. Drain the last 96. Each release checks the head against the entire original sample before timing `acknowledge`. ACK here means a **local release**, with no network traffic.

| Backend | Mean append | Peak append | Mean ACK | Peak ACK | Programmed per sample including ACK | Sector erases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RAM | 2.06 µs | 37 µs | 1.75 µs | 15 µs | 0 B | 0 |
| LittleFS | 56,557.44 µs | 260,362 µs | 10,277.26 µs | 192,584 µs | 1,938.28 B | 486 |
| Flash ring | 1,130.90 µs | 53,517 µs | 878.52 µs | 10,163 µs | 60.38 B | 8 |

[LittleFS 2.11.3](../LittleFs/little_fs.cpp) closes each append and persists the head position. The [ring](../FlashRing/README.md) uses fixed slots and programs a release marker. These results apply to those choices. Batching commits changes what a successful append can promise. The counters measure successful partition calls and exclude the initial clear and open. They cannot establish device lifetime.

The [file queue](../LittleFs/README.md#what-the-host-measured) has a useful cross-check. At most five 48-byte records fit inline with a 256-byte cache. Every subsequent append to the same 80-record file copies the growing partial block into a newly erased sector. Six full files and a final 32-record file require at least `6 × 75 + 27 = 477` erases. The observed 486 includes metadata activity. The report also checks a lower bound on programmed bytes, allowing one record per inline append, the entire growing file for each larger append and one 16-byte program unit per release.

### Full queue and recovery

Fill to each store’s own limit. Reject a further append and an acknowledgement for the second item. Release the head, append one more record, then reset over USB. Check the restored depth, compare every retained sample from 514 onward in order and release each one. The RAM test expects an empty queue. Different capacities make the full and drain totals unsuitable for a direct speed comparison.

The slowest LittleFS append took 1.193 s while filling. Its slowest release took 1.401 s while draining. The ring’s corresponding maxima across all phases were 60.563 ms and 10.169 ms. Keep these waits off the sampler and BLE callbacks. Check storage worker stack and latency again with radios active. These figures use one complete run per backend, without competing application tasks or physical power cuts.

The main task’s steady runtime counter advanced by 4,117 µs on RAM, 31,881,453 µs on LittleFS and 780,316 µs on the ring. Elapsed times were 0.380, 36.840 and 1.280 s respectively. Elapsed time includes the periodic yields and head checks. Reading the task counter forces an extra scheduling delay outside that timer. A nearly empty drain can report more task time than elapsed time. Avoid deriving a precise CPU percentage from those intervals.

The replay allows two ticks of slack for task time at 100 Hz. This is a sanity check for the dedicated bench. It bounds scan and program traffic by the [40 MHz dual-line bus](sdkconfig.defaults), at most 10 bytes per microsecond before overhead, and counts at least one microsecond per successful flash operation. The internal memory bound includes 512 KiB of DIRAM and up to 16 KiB of RTC RAM. Recheck those assumptions and the C6 store object sizes when changing targets, build settings or layouts.

## After the startup changes

On 25 December the same C6 repeated all three full workloads after the [storage changes](../../../Research/Trials.md#offline-storage). The RAM image was unchanged. Both persistent images changed and used the same 256 KiB partition as before. The difference in the ring is visible on **first open**. After checking the whole blank region the new image programmed 12 bytes with zero erases in 194.234 ms. The earlier image programmed 12 bytes with one erase in 238.075 ms. These are two observations. The erase count follows from the new protocol. The time difference can vary.

| New capture | App bytes | Static DIRAM bytes | Restored | Reopen | Mean append / release over 512 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [RAM](retest/ram.txt) | 136,272 | 48,872 | 0 / 128 | 3 µs | 2.06 / 1.65 µs |
| [LittleFS](retest/littlefs.txt) | 162,848 | 47,252 | 3,840 / 3,840 | 1,290,147 µs | 59,003.92 / 10,279.05 µs |
| [Flash ring](retest/flash.txt) | 142,272 | 45,786 | 3,969 / 3,969 | 280,623 µs | 1,150.65 / 878.56 µs |

The steady write and erase counts repeated exactly across all three builds. The slowest LittleFS append and release across all phases took 1.211 and 1.401 seconds. The ring reached 60.563 and 10.169 milliseconds. Check [paced operations](../Pacing/README.md) before using a tight loop to predict latency on a sensor schedule. The [timed USB resets](../Restart/README.md) exercise a different point in the handoff from a reset after a successful fill.

## Repeat on the dedicated C6

**The capture replaces the application. Each flash-backed trial erases the outbox.** Use the [USB bench](../../Bench/README.md) to identify the exact physical C6 before flashing. With `USB_HOST` and `BOARD_ID` set, run from the workspace root. Use a fresh output directory and keep the intermediate USB logs private.

```sh
set -eo pipefail
# Activate your ESP-IDF environment first.
out=$(mktemp -d)
cd Examples/OfflineStorage/Comparison
for profile in ram littlefs flash
do
    ./build.sh "$profile"
done
python3 -B images.py > "$out/images.json"
for profile in ram littlefs flash
do
    ./capture.sh --erase-outbox "$USB_HOST" "$BOARD_ID" "$profile" "$out/$profile" > "$out/$profile.txt"
done
python3 -B report.py "$out"
```

[Image inspection](images.py) checks the partition table and image identity. [Capture](capture.sh) sends one command per reset. The flash-backed runs used the same sequence manually. We repeated the RAM run using the script when the final build changed the image by 48 bytes. The table uses that repeat and the checked-in manifest identifies all three recorded builds. The first reset after clearing the ring captured zero console bytes. The next reached `READY store=flash` before the host issued `START EMPTY`. We cannot infer the state of the first boot from an empty capture. No extra clear occurred between fill and verification. A fresh directory gets the same structural checks as the archive, without requiring the old timings or checksums. The archived ring image erased sector zero during first open. The [current ring](../FlashRing/README.md#how-recovery-works) skips that erase. Replay requires the initial count appropriate to each image. Both paths exclude the first open from the steady workload.
