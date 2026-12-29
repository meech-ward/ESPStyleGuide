# A durable queue on littlefs

**Measure writes with work waiting.** The same 512 readings and 512 receipts produced nearly twelve times as many programmed bytes when 96 readings stayed pending. With an immediate receipt, a one-record file fits in littlefs metadata. With a backlog, growing each file and closing it after every reading repeatedly copies its partial data block.

## Run the example

From the workspace root, use the first two commands for a simulated 256 KiB NOR partition. The last two build the [common comparison firmware](../Comparison/main/main.cpp) for the C6. None of these commands flashes a board.

```sh
./Examples/OfflineStorage/LittleFs/check.sh
SANITIZE=1 ./Examples/OfflineStorage/LittleFs/check.sh
# Activate your ESP-IDF environment first.
./Examples/OfflineStorage/Comparison/build.sh littlefs
```

Both paths run [prepare.py](prepare.py). The first run needs internet access. It stages [upstream littlefs v2.11.3](https://github.com/littlefs-project/littlefs/releases/tag/v2.11.3) and its BSD license in the ignored workspace cache. Each run checks the five pinned file hashes. Building the [component](CMakeLists.txt) directly requires running the preparation script first. The C6 build uses ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C23 and GNU C++26, size optimization, exceptions and RTTI off.

## One task owns the queue

1. Keep [one instance](little_fs.hpp) alive. Its three 256-byte caches and eight-byte lookahead buffer belong to the object. The build disables littlefs heap allocation. Serialize all calls. Copy the oldest reading to the network worker so flash remains available while waiting for a receipt.
2. Call `open()` on a dedicated, writable, unencrypted `outbox` partition at `0x320000`, data subtype `0x40`, with 64 sectors of 4,096 bytes. [The adapter](little_fs.cpp) formats only after a mount reports corruption **and every byte reads as erased**. It checks a volume tag, contiguous segment names, record counts, the acknowledged prefix and each pending record's checksum. Preserve a failed volume for diagnosis. Even first-time initialization can lose power before the volume tag commits.
3. A successful `append(sample)` includes successful file close. A [record](../Common/storage.hpp) occupies 48 encoded bytes with explicit byte order, version and checksum. The queue holds up to 3,840 pending readings in 80-record files. At exactly five seconds per reading that covers 5 hours 20 minutes. The 48-file payload budget leaves space for an extra partially consumed file, filesystem metadata and copy-on-write. At the configured bound a new offer returns `Error::full` and leaves existing work in place.
4. `oldest()` returns an owned copy, an empty optional or an error. Preserve the boot, sequence, destination, original time and value through retries. Require a matching receipt from the intended receiver before calling `acknowledge(id)`. A stale ID cannot release the head. A successful release persists either a one-byte cursor attribute on that file or removal of the fully consumed file.
5. A storage failure during operations closes the mount. Reopen and inspect the recovered queue before deciding what to retry. A failed close can still leave a complete record on disk. Compare by ID and content at the receiver. This queue assumes its producer creates a unique ID for each reading. It does no admission-time deduplication.

The cursor is part of the head file. A newly created tail can be empty if creation survived and the first data write did not. On recovery it remains available for the next append. A truncated record, missing interior file or invalid record blocks recovery. There is no independent inventory capable of detecting every lost file on a damaged volume.

## What the host measured

[The test](Tests/check.cpp) runs the actual filesystem and queue over simulated partition functions. The host used Apple Clang 21 with optimization at `-O2`. Both normal and address/undefined behavior sanitizer runs produced the following counts.

| Workload on a fresh volume | Programmed bytes | 4 KiB erase calls |
| --- | ---: | ---: |
| 512 appends, each immediately acknowledged | 83,232 | 21 |
| 512 appends, keep 96 queued then drain | 992,400 | 486 |
| Fill to 3,840 readings without receipts | 7,623,440 | 3,649 |

The first two rows exclude formatting. The fill includes it. Metrics count successful partition requests, including filesystem metadata, since this object's construction. These counts describe this particular layout and sync schedule. They cannot predict a flash chip's lifetime. See [upstream design notes](https://github.com/littlefs-project/littlefs/blob/v2.11.3/DESIGN.md) for littlefs's copy-on-write design.

The host also filled to capacity, rejected overflow and stale receipts, reused the first released slot, replaced a full queue with new records and verified order across fresh mounts. It simulated **120 cuts** at program or erase boundaries during append, cursor update, metadata compaction and segment removal. Each attempt stopped before the operation, after one byte, halfway or after all bytes but before reporting success. Recovery required the exact prior or completed state, followed by a successful append and receipt. Corrupt nonblank media remained untouched. In a scratch copy, ignoring a close error failed the interrupted-append test. Physical power failure and real flash endurance remain unmeasured.

The first format has its own failure mode. In 20 simulated cuts during initial format and tag creation, six images reopened as empty queues. Fourteen repeatedly returned `Error::corrupt` without another erase or write. A nonblank volume with a missing tag can be an interrupted installation or someone else's data. Keep it intact until the operator can distinguish those cases. Only reprovision a disposable volume after confirming its identity. The adapter now also rejects a read-only partition before mounting. The recorded C6 benchmarks predate that guard.
