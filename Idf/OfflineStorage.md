# Which readings should survive a restart?

A display that was offline for ten minutes needs the newest reading and its age. A recorder may need every conversion it missed. Keep one live state for the display and a separate queue of unconfirmed work for the recorder. Neither needs to wait on the other.

[Compare RAM, files and a partition](../Examples/OfflineStorage/Comparison/README.md) · [Follow one upload](../Examples/RoomMonitor/main/durable.cpp) · [Replay the device trials](../Examples/OfflineStorage/Delivery/README.md)

## Name the point where responsibility changes

| Observation | Promise | What can still happen |
| --- | --- | --- |
| `archive=queued` | The sampler handed over a copy without waiting | A reset can still lose it. A full persistent store can refuse it |
| `STORE saved` | The storage owner completed the local commit | A reboot can change the sender's boot and clock |
| Server reports `stored` | SQLite committed the original identity and values | The reply can be lost |
| `SEND … result=ack` | The client checked the receiver and exact reply | Restart before local release can cause a repeat |
| `STORE released` | The oldest entry is retired locally | Its bytes may remain until sector reuse |

If the producer promises persistence to its caller, give it a completion event after local commit. A queued offer alone cannot keep that promise. Count an offer that never entered RAM separately from a record the flash owner could not append. Preserve the first error when cleanup also fails.

## Use one owner and a copied head

Give one task exclusive access to the medium. Keep an explicit bound for incoming work during a slow erase. A separate worker should wait on the link, perform TLS and return a receipt to that owner. Pass a small value by copy. This lets an upload outlive a queue operation and avoids giving another task a pointer into a sector it might erase.

Use [a typed error and an optional value](../Cpp/Results.md) when both an empty queue and a failed read are possible. [Room Monitor](../Examples/OfflineStorage/README.md#read-the-c-from-the-caller) uses `std::expected<std::optional<Sample>, Error>`. An empty queue is ordinary idle time. A read error leaves the head unknown. Stop advancing and recover explicitly. Make one owner responsible for any retry after an ambiguous write.

## Keep identity through delivery

1. Assign the identity at acquisition. Save the boot token, sequence, original measurement and acquisition time together. Uptime orders readings within one boot. It cannot measure a power outage.
2. Bind the record to its intended recorder. A route can change without moving the data to a different account. Before rotating a trust anchor or replacing the recorder, decide how to drain or migrate existing work.
3. Send the same identity and body again after a lost reply. The [receiver](../Examples/RoomMonitor/Archive/serve.py) can confirm an identical repeat and reject a different payload under the same key. Check the reply before releasing just that head. A successful network write is insufficient.
4. Decide who can confirm work. The lab assumes one producer, a trusted setup link and a dedicated receiver. Before using real data, address [identity and permission](Security.md), storage confidentiality and retention after release.

**Reuse the connection while each receipt still confirms one record.** In a [C6 upload experiment](../Examples/OfflineStorage/Burst/README.md#measured-on-the-c6), a task held one client for up to 12 PUTs while work was ready. A missing reply retired the connection. The task kept the sample and retried its identity on a new connection. Over 96 readings, request time fell from 52.38 to 22.02 seconds in the normal trial. Holding the client left about 28 KB less internal heap free between calls. Budget for that live client, a cold start and a second request after a lost receipt before choosing reuse.

## Budget both time and space

Choose a backlog duration, then size for the fastest arrival rate you intend to support. Add existing work and room for sector rotation. Test the first append after a full queue releases one reading. If the receiver cannot process new arrivals faster than the sensor produces them, extra flash only postpones the next overflow.

Work in records per second first. In the [full C6 run](../Examples/OfflineStorage/Backlog/README.md) the sensor added about 0.211 readings/s. Between the first and last preloaded releases the recorder confirmed about 1.38 readings/s. At that pace the queue shrinks by roughly 1.17 records/s. Dividing 3,969 by 1.38 predicts 48 minutes to clear the old records. Dividing by 1.17 predicts 56½ minutes to catch up with the sensor. [Try other rates](../Examples/OfflineStorage/Backlog/explore.html) against the measured trace. Allow separately for the initial wait for a receipt. During that wait 12 new readings had nowhere to go.

- **Start with RAM** for replaceable data. Keep settings in [NVS](Drivers.md). Measure storage specifically for history.
- **Try a filesystem** when files and interoperability help. Measure the actual flush policy at your expected backlog. Closing a partially filled segment at every save proved costly in [this comparison](../Examples/OfflineStorage/Comparison/README.md).
- **Use a dedicated partition** when a fixed format and its recovery code earn their cost. Reserve and validate its boundaries. Encode fields explicitly. Version the format, reject bad records and treat a CRC as a corruption check. Test interrupted appends, releases, reclamation and wraparound. Never format silently after an open error.

Treat the **very first write** as its own failure case. A rotation can leave durable permission to discard the next sector. Startup on blank media has no predecessor. Verify the region before use and avoid erasing it again. If the first header tears, [seal it in a fresh word](../Examples/OfflineStorage/FlashRing/README.md#how-recovery-works) only after proving what was in progress. Cut the repair in the test too. Honor the [driver's erased-space requirement](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/storage/partition.html) in the fake.

Inspect the longest conversion interval, storage pauses, queue depth and stack low points while the backlog drains. A [sector change](../Examples/OfflineStorage/Rotation/README.md#what-changes-when-each-pair-counts-once) took the median C6 append from 0.684 to 57.98 ms. BLE write requests had higher peaks in all ten matched windows, yet four of those peaks occurred outside the append. Time the entire call and the callback separately before assigning blame. Replay the receiver's committed values against the original samples. A final depth of zero alone also describes an empty queue after data loss.

**Preserve the real call order when measuring.** In [48 C6 pairs](../Examples/OfflineStorage/Pacing/README.md), a release immediately after saving took a median 356 µs. A release after idle took 6,449 µs, including a one-tick delay on every call. Even inserting a 64-byte diagnostic read moved a similar delay into the next save. Measure both the tight loop and the intervals the application actually uses.

**Resolve ambiguous writes from storage.** In [40 C6 resets](../Examples/OfflineStorage/Restart/README.md#what-survived-40-resets) two 53 ms host delays left different states. The next record was committed in only one of them. Recover the queue and compare identities before resubmitting an uncertain append. Test rare intermediate states in a simulator even if the board never reaches them under USB reset.

## Verify the live view and history separately

Record acquisition, admission, commit, acknowledgement and release in one ordered stream. Bracket external observations with that stream. In [twelve hours on three boards](../Examples/OfflineStorage/Endurance/README.md#twelve-hours-on-the-bench), the display skipped 257 conversions that the Pi stored. With [a full queue](../Examples/OfflineStorage/Backlog/README.md), the display showed 12 conversions the Pi never saw. An acceptance test must state which outcome matters to each consumer.

Compare current free heap at the same stage of recovery across repeated events. A boot minimum remembers even one early allocation. [Matching minutes six hours apart](../Examples/OfflineStorage/Endurance/Trends.md) gave six median changes between −14 and +4 bytes while individual pairs varied by several KiB. Keep the missing and unmatched counts with those comparisons. Sample during backlog and at idle separately.

## Moving off the bench

**Time comes before the first HTTPS request.** The [sample boot](../Examples/RoomMonitor/main/main.cpp) can acquire data before USB supplies the clock. It joins Wi-Fi afterward. With asynchronous SNTP, an IP address can arrive before a usable clock. Gate the uploader on a [time synchronization event or bounded wait](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/system/system_time.html#sntp-time-synchronization). Keep sampling during the wait. Keep certificate verification active. A corrected clock or repaired recorder may leave the network connection unchanged. The [durable uploader](../Examples/RoomMonitor/main/durable.cpp) retries the same record after about a minute in that case. A new link can wake it sooner. Sending the same receiver address again leaves the route unchanged.

**Name the next event for each error.** If a receiver can recover on the same route, a disconnect is a poor wake condition. Bound the wait and repeat every identity and receipt check. Give an expiry date and recovery path to disposable lab keys. For a long-lived device, plan certificate renewal separately from the identity used to route old records. Preserve pending data during migration and prove a matching receipt before retiring each record. In the [two-boot exercise](../Examples/OfflineStorage/Repair/README.md) the C6 added 13 readings while waiting and recovered without a new lease. In the [receiver change](../Examples/OfflineStorage/Snapshot/README.md#what-a-receiver-change-looked-like) all 3,969 pending readings remained tied to the old destination. A timer can address a temporary refusal. A different destination requires a migration decision.

**The flash format is part of the board profile.** Both persistent examples require the dedicated writable, unencrypted 256 KiB partition at `0x320000`. That offset is a deliberate bench check. Revisit it and migrate pending data before moving the partition for OTA. The ring uses separate four-byte commit and retirement writes. ESP-IDF [requires encrypted partition writes to use 16-byte offsets and lengths](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/storage/partition.html). Enabling a flag cannot convert existing records or make those writes valid. For confidential history choose a storage design that supports the required protection and repeat recovery tests on that configuration.

**A working display can coexist with a stopped recorder.** Distinguish an empty queue from a pending head that cannot advance. Report admission loss, failure to commit, the current blocking reason and progress since the last successful receipt. Keep those separate from the health of the sensor and the storage used for settings.
