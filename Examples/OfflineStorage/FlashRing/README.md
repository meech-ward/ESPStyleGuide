# A flash queue that survives restart

Use [FlashRing](flash_ring.hpp) when a single storage task needs bounded FIFO history across resets and can reserve a dedicated unencrypted partition. The [comparison firmware](../Comparison/main/main.cpp) fills the queue, refuses another entry, releases one, appends again and verifies the remaining entries after reboot. Start with the host checks from the repository root.

```sh
./Examples/OfflineStorage/FlashRing/check.sh
SANITIZE=1 ./Examples/OfflineStorage/FlashRing/check.sh
```

## What the caller can rely on

- Call `open()` once before use and check its result. Only one task may access this partition. The caller assigns a unique boot and sequence per sample. Preserve that identity and the receiver binding on every retry.
- A successful `append(sample)` means the partition driver accepted both the encoded body and its commit marker. A full queue refuses the new sample. The live reader can continue independently.
- `oldest()` returns a copy. Send that copy to the correct receiver. Only after a matching receipt, pass its original `id()` to `acknowledge`. The queue checks boot and sequence against its current head. Replaying a receipt for a retired sample cannot advance the next one.
- Treat an I/O error during a mutation as uncertain. Reopen and inspect the queue before continuing. A completed write may have lost its success report. An interrupted acknowledgement may leave the same sample pending. Have the receiver deduplicate by identity and check repeated payloads. A reported corruption needs investigation. Preserve the medium for diagnosis. The [host reader](../Snapshot/README.md) can inspect a copy without changing the original.

## Why reserve a whole sector?

The [partition table](../Comparison/partitions.csv) assigns `outbox` 256 KiB at 0x320000 with data subtype 0x40. The [implementation](flash_ring.cpp) checks that layout before any write. Each of 64 sectors has one 64-byte header area and 63 fixed 64-byte slots. The queue limits clean occupancy to **3,969 samples**, or 5 h 30 min 45 s of arrivals at one every five seconds. The [long sensor capture](../Delivery/README.md) averaged about 4.74 s per conversion. That rate would fill an empty ring in about 5 h 14 min. Budget from the fastest sustained arrival rate and the starting backlog. A partly consumed sector can still hold the head. The extra sector lets a healthy full queue accept one more sample after a single acknowledgement, even across wraparound.

Each slot holds the [48-byte versioned payload and CRC](../Common/storage.hpp), a commit word, two acknowledgement words and a spare word. A torn body without a commit occupies a slot until the sector is recycled. Repeated interruptions can therefore cause an early `full`. Reclaim never erases the sector containing the oldest outstanding sample.

On a clean cycle each append programs 52 bytes and each acknowledgement programs eight bytes. Rotating to the next sector costs 24 more programmed bytes and one sector erase every 63 appends. A clean first start programs 12 bytes with no erase. Metrics count successful partition calls from construction. Failed calls may have changed flash. Timing, device wear and energy are separate measurements.

## How recovery works

1. A blank partition gets a format tag and a serial paired with its bitwise complement. Bootstrap has no predecessor to authorize an erase. If the first 12 bytes hold only a subset of the programmed bits of the first identity, scan **all** remaining bytes for erased space. Only then can a single bit in the fresh word at byte 24 stand for that interrupted first identity. The next open recognizes that bit even after appends. A full wrap retires it. The ordinary first header is unchanged. Older readers refuse a repaired first sector until it has been recycled.
2. The worker writes the body before touching the commit word. Recovery ignores an unmarked torn body, checks every pending body and rejects bad checksums. A released record still needs valid structural markers and FIFO order. Its old payload can no longer block the next upload if a byte decays. An acknowledgement starts with an intent word and completes by programming one bit in a fresh word. After an interrupted intent, the same head can be retried without writing over those bits.
3. Before erasing a reusable sector, the current sector records permission to reclaim its physical successor using the same two-word protocol. The new sector identity must land before a final bit in the predecessor closes the handoff. Only then can data enter the new sector.
4. On restart the newest valid identity determines scan order. An unfinished handoff either authorizes retrying that one erase or needs only the final predecessor bit. Scanning reconstructs the first outstanding slot, occupancy and next write position. An inconsistent generation chain or retired record after a pending record stops recovery.

The first sector is different from sector rotation. A fresh erase with a power cut can leave unexpected bytes, including on a previously blank sector. Nothing before sector one can tell recovery that those bytes are disposable. A new startup therefore writes only verified erased space. The [partition API](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/storage/partition.html) requires an erased destination. Completing a partially programmed word by writing the same value again would break this rule.

## Failure checks and limits

[The host simulator](Tests/check.cpp) supplies only the partition calls. It runs the same C++ implementation, rejects programming non-erased bytes and checks three full wraps with the queue kept at capacity. Both normal and sanitizer builds exercise 2,375 simulated interruptions. These include scattered subsets of programmed bits, ordered prefixes, sparse erases, 63 consecutive torn appends, retries and lost success reports. A second interruption can land in the first header repair, a repeated erase or a predecessor’s final bit. With one vacancy and 3,968 pending samples, the test also leaves zeros or patterned bytes in the authorized victim and verifies every retained value after retry. Three scratch changes each failed the suite when they ignored the boot ID, scanned a partly erased sector or recovered torn slots as pending.

The mostly empty queue takes a different path. In `intermittent_delivery()` the host appends and acknowledges 32,319 readings across 34 boots. Eight outages each leave 127 readings spanning a physical wrap. After each open, append and release, the test compares the oldest record and depth with an independent FIFO. The fake partition counts 1,951,440 programmed bytes and 512 sector erases, eight per sector.

This is a model of interrupted operations. It assumes an intact neighboring sector, one-way programming, stable reads of **every** bit affected by an interrupted write and successful driver calls that really persisted. A bit that reads differently on a later boot can strand the entire queue. The test that changes a release bit between opens shows one such refusal. A failed open never grants permission to erase. Preserve a [snapshot](../Snapshot/README.md) before further work. It cannot demonstrate electrical brownout behavior, arbitrary multi-bit corruption detection, flash endurance or exact-once delivery. The format also assumes this little-endian target and unencrypted partition. The counter stops at the last 32-bit sector serial.
