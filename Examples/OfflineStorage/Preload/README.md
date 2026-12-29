# Put the Room Monitor outbox near capacity

Use this **test-only** image on the dedicated 4 MB XIAO ESP32-C6. At one sample every five seconds, 3,969 samples represent 5 h 30 min 45 s of backlog. This fixture writes synthetic samples directly through [FlashRing](../FlashRing/README.md). It skips the wait, so it cannot measure battery life, radio behavior or scheduling during an outage.

## Build and check

From the workspace root, with the same **public CA certificate** used for the [durable Room Monitor](../../RoomMonitor/README.md), run

```sh
# Activate your ESP-IDF environment first.
Examples/OfflineStorage/Preload/check.sh
SANITIZE=1 Examples/OfflineStorage/Preload/check.sh
Examples/OfflineStorage/Preload/build.sh /path/to/public/ca.pem
```

The host check drains all 3,969 samples in order through the real ring on simulated flash. It checks malformed input before any partition lookup, occupied and damaged media, a failed append and a damaged payload before the final scan. The build produces `.build/esp32c6/room_preload.bin` and `room_preload.elf` here. It shares the [partition table](../Comparison/partitions.csv) with the durable profile. The public PEM supplies the same destination fingerprint as the monitor. The app embeds only the derived value and needs no network credentials.

## Run once

1. Use a dedicated bench receiver. Keep a fresh, unique synthetic boot ID for each trial so its records cannot collide with a previous run. Allow only the test receiver to ingest them.
2. Flash the preload image to the sensor board without erasing the outbox. Wait for `PRELOAD ready elf=<64 lowercase hex> destination=<16 lowercase hex>` on USB Serial/JTAG. Check the ELF digest against your build and the destination against the durable image.
3. Send `FILL <boot> <count>` followed by LF. Use exactly one space between fields, 16 lowercase hex digits for a nonzero boot ID, and decimal 1 through 3969 with no leading zeros. For example, count 3968 leaves one slot for the real sensor. Blank LF lines are ignored. The first other line consumes the attempt, even on a fault.
4. Expect `PRELOAD complete boot=<boot> count=<count> depth=<count> us=<elapsed>`. The time includes opening, writing, yielding every 16 rows, reopening, checking depth and comparing the head. The final scan checks committed record integrity. Reconcile all values separately at the receiver.
5. Flash the **durable** Room Monitor without erasing storage. For each sequence `i` from 1 through count, expect the supplied boot ID, `time_ms = 5000 * i`, `ppm = 400 + i % 700`, `temp_mc = 20000 + i % 1000` and `rh_milli = 40000 + i % 5000`. Distinguish fresh sensor rows by boot ID.

On `PRELOAD fault=<reason> count=<confirmed>`, stop. A `command` fault precedes any outbox access. An `open` or `nonempty` fault prevents appends. Opening uses the ring's ordinary initialization and recovery rules. For `append` or `verify`, the count is the number of successful append calls. A failed write or lost reply can leave records on flash. Preserve the outbox and inspect it using the durable reader before another trial. The fixture never acknowledges samples.
