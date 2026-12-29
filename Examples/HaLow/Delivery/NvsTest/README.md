# Which state survives an interrupted save?

The receiver needs its saved ledger to recognize a duplicate after a restart. The sender needs its unconfirmed queue. In our [one-key control](single.cpp), the SDK returned a flash error and the next boot found **neither image** at one write boundary. [The firmware](../store.cpp) now leaves the current key untouched and writes the next revision to the other key.

## Repeat the experiment

From the workspace root, replay the [archived observations](observations.txt) without a device or the SDK. The last two commands repeat the experiment with ESP-IDF's Linux target and compare every row.

```sh
lab=Examples/HaLow/Delivery/NvsTest
python3 -B "$lab/replay.py"
# Activate your ESP-IDF environment first.
"$lab/check.sh"
```

The [probe](main/probe.cpp) links the control first, then the same store used by the firmware. Each process starts with a new temporary flash file and the [app's partition table](../partitions.csv). The probe arms the SDK's write failure hook immediately before calling `save`. The cut counts four-byte words. An exact boundary can write all the bytes of an operation and still return a failure. Each run closes the partition, reinitializes NVS on those bytes and compares all twelve recovered words. It repeats the restart and requires the same result. Build files stay in `work/bench/r24/nvs`.

## What the cuts showed

| Save | Earlier cuts | Cut 36 | Cuts 37–38 | First success |
| --- | --- | --- | --- | --- |
| One key, replacing a saved image | Previous at 0–26 and 28–35. Missing at 27. | Next | Next | 39 |
| Two keys, initial seed | Missing at 0–35 | Next | — | 37 |
| Two keys, second save | Previous at 0–35 | Next | — | 37 |
| Two keys, overwriting the older slot | Previous at 0–35 | Next | Next | 39 |

Cuts 0–36 reported `ESP_ERR_FLASH_OP_FAIL` (24577). Where a key was being replaced, cuts 37–38 reported `ESP_ERR_NVS_REMOVE_FAILED` (4360). **A failed save leaves the outcome uncertain.** Stop, reopen on the next boot and recover before accepting another reading. Do not send a success acknowledgement for a failed save.

In all 72 two-key runs that recovered the previous image, a subsequent save and restart restored the intended update.

## How much did NVS write?

The healthy third save wrote **152 bytes** in the partition emulator with no sector erases. A separate run made **512 healthy saves** on the 24 KiB partition. It wrote 78,432 bytes and erased 12 sectors. Every 32 saves the probe reinitialized NVS and compared all twelve words to the most recent update. All 16 checks passed. Counters start after opening the namespace and include NVS metadata and padding. These measurements cover one workload and cannot predict flash lifetime.

## What the format protects

The `delivery` partition contains a `state` namespace. Its `odd` and `even` keys alternate. Each little-endian 60-byte blob contains a format tag, a nonzero revision, twelve application words and a CRC-32 over the first 56 bytes. Only the single owner advances the revision, including when an explicit bench seed replaces an earlier run. The counter stops before wrapping. The loader checks each present record, slot parity and adjacent revisions. A malformed record stops recovery even if the other key looks sound. The caller checks the role and run ID.

If NVS reports both keys missing, recovery stops. With only one visible key the loader uses that image. **Removing the newest key after a successful save exposed stale state.** In a separate control the probe deleted revision 3 through NVS and recovered revision 2. The remaining bytes cannot distinguish that damage from an interrupted write into the other key. The slots share a partition and may share a sector.

These are simulated write errors during the first three saves on ESP-IDF 6.1.1. The Linux target used Apple Clang 21.0.0, GNU C++26 and `-Og`. The experiment leaves page reclamation during interruption, physical power loss, wear and arbitrary damage after acknowledgement untested.
