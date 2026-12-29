# Can the receiver detect a missing acknowledged record?

**Yes, if a separate key still records its revision.** In the [original two-slot experiment](../README.md), deleting revision 3 exposed revision 2. With a third NVS key called `floor`, the same deletion stopped recovery and refused a new seed. This is a Linux-only experiment. The board firmware still uses two slots.

## What the extra write buys

The [variant](store.patch) commits the record, then writes its revision to `floor` with `nvs_set_u32` and commits again. A successful save requires both commits. After an error, stop processing until the next boot. A caller may acknowledge a recovered reading only after storage succeeds and the application verifies the role and run.

The loader validates both slots as before. It then reconciles the newest visible revision with the floor.

| Observation | Decision |
| --- | --- |
| Neither a record nor a floor exists | Report missing on load. Allow an explicit first seed. |
| Revision 1 exists alone without a floor | The initial seed may have stopped before writing the floor. Commit 1 before returning the image. |
| Newest revision equals the floor | Use that record. |
| Newest revision is one above the floor | The last save may have stopped between commits. Advance the floor before returning the image. |
| The floor is zero, ahead, more than one behind, or missing after revision 1 | Stop. A later missing floor also blocks a fresh seed on this partition. |

Repair can itself fail. In the [probe](probe.patch) we stopped a save at cut 36, leaving a new record with a missing or older floor. We interrupted `load()` while it repaired that floor. **All 21 failed repairs withheld the image.** The next clean restart recovered the new image in all 23 cases, including the two successful controls. After a reported success, the probe examined the floor directly after reinitialization, before a second load could repair anything.

## Compare the costs

Both versions use the same 24 KiB partition. Over 512 healthy updates, each probe reopened NVS every 32 saves and verified the latest image 16 times.

| Emulator observation | [Two slots](../observations.txt) | [Two slots plus floor](observations.txt) |
| --- | ---: | ---: |
| Healthy third save, bytes written | 152 | 192 |
| 512 saves, bytes written | 78,432 | 99,392 |
| 512 saves, sector erases | 12 | 16 |
| Deleted newest acknowledged key | Loaded the older revision | Stopped |

The floor increased bytes written by 26.7% in this workload. For the 145 save cases we swept four-byte boundaries from zero through the first reported success. The initial seed succeeded at cut 46, the second save at 47 and the first overwrite at 49. At cuts 0–35 the seed remained missing and updates recovered the prior image. At 36 and beyond, recovery returned the next image, even on some failed saves.

Use the marker when losing the newest key could make an old command run twice and stopping for recovery is acceptable. It adds a second commit to every save, and recovery may now write flash. The keys share one partition. Losing both the floor and the newest record, restoring a whole older partition, or malicious changes can defeat this check. The emulator exercised write failures on early saves and healthy page rotations. Physical power cuts and failures during page reclamation remain untested.

## Repeat

Run the first two lines from the workspace root for the offline check. The last two repeat the measurement with ESP-IDF 6.1.1's Linux target, Apple Clang 21.0.0, GNU C++26 and `-Og` on the recorded host. The script applies patches to staged copies under `work/bench/r24/floor` and uses two build jobs.

```sh
lab=Examples/HaLow/Delivery/NvsTest/Floor
python3 -B "$lab/replay.py"
# Activate your ESP-IDF environment first.
"$lab/check.sh"
```
