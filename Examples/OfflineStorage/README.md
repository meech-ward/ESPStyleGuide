# Keep a reading until the recorder has it

Start with the consequence of losing a conversion. For a panel, the next fresh sample often replaces the old one. For a history, a ten-minute Wi-Fi outage can leave a permanent gap. Make these two decisions independently, even on one C6.

| Need | Example | What happens at reset |
| --- | --- | --- |
| Several readings in flight, occasional loss acceptable | [RAM FIFO](Ram/README.md) | The new process starts empty |
| Files with a persistent cursor | [LittleFS segments](LittleFs/README.md) | Reopen the files and validate the head |
| A fixed number of small, uniform records | [Flash ring](FlashRing/README.md) | Scan committed slots and replay from the oldest pending identity |
| A live sensor, local edits, HTTPS recorder and flaky link | [Room Monitor delivery](Delivery/README.md) | Reopen the ring before sampling, then upload across boot boundaries |

Run the first three against the [same C6 workload](Comparison/README.md). The ring erased eight sectors during 512 saves and releases. The file implementation erased 486. Both recovered all pending samples after a USB reset. The file result depends on its per-reading commit policy. A different file layout or permission to batch writes calls for a new comparison.

[Fill all 3,969 slots](Backlog/README.md) and observe 734 live conversions. The display saw every one, while 12 were missing from the recorder. [Compare client latency](Rotation/README.md) during flash erases and ordinary appends. [Explore a twelve-hour run](Endurance/explore.html) with 9,112 readings in SQLite, 8,855 shown live and 1,438 successful BLE reads. [Replay all three observers](Endurance/README.md#exercise-the-analysis-on-a-laptop) to see where the identities diverged.

[Compare fresh and reused HTTPS connections](Burst/README.md#measured-on-the-c6). For 96 readings ready to send, sharing a connection for up to 12 PUTs cut time inside requests from 52.38 to 22.02 seconds. Each commit still needs its own verified receipt. The [panel comparison](../AirDisplay/README.md#compare-new-and-persistent-connections) measures a different workload with a pause after every GET.

[Recover a stopped queue](Snapshot/README.md) before changing the recorder. [Test recovery over USB](Restart/README.md) on a separate blank outbox. [Exercise a wrong clock and a repaired recorder](Repair/README.md) without disabling certificate checks.

## Read the C++ from the caller

[The common header](Common/storage.hpp) gives all three implementations the same value types. There is no virtual base class. The benchmark compiles one concrete store per image. The integrated monitor [names the ring directly](../RoomMonitor/main/durable.cpp).

```cpp
const auto next = outbox.oldest();
if (!next) {
    return std::unexpected(next.error());
}
if (!*next) {
    return {};  // Healthy and idle.
}
const auto reading = **next;
```

This excerpt assumes a caller returning `offline::Status`. `std::expected<std::optional<Sample>, Error>` distinguishes a failed read from an empty queue. Copying the sample into an uploader's queue leaves ownership of flash with the storage task. An acknowledgement must name the original head. A full store refuses the newest reading. A write with uncertain outcome stops the owner until it can inspect the medium again.

## Run the checks

From the repository root, the first two commands work offline. The third prepares [pinned upstream sources](LittleFs/prepare.py) in the ignored workspace cache on first use.

```sh
./Examples/OfflineStorage/check.sh
./Examples/RoomMonitor/DurableTest/check.sh
SANITIZE=1 ./Examples/OfflineStorage/check.sh --littlefs
```

The [hardware comparison](Comparison/README.md) erases the selected outbox. The [application trial](Delivery/README.md) preserves it. Use a dedicated board and know which image last owned the region. Never switch between file and ring formats over uncollected data. Both store plaintext. USB resets and simulated write interruptions leave real supply collapse and flash endurance unmeasured.
