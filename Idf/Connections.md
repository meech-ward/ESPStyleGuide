# Connections and delivery

[ESP-IDF guide](../ESP_IDF.md) · [Physical test matrix](../Examples/Connections.md) · [Composing an application](../Examples/Composition/README.md)

Start with the first useful operation after a disconnect. A display needs the age of a value, a recorder needs the next unconfirmed row, and an output needs a fresh command.

[Rejoin a service](#reconnecting-a-consumer) · [Refresh a viewer](#when-can-a-viewer-say-live) · [Share state](#when-several-connections-share-a-feature) · [Read a long BLE value](#one-ble-read-several-fragments) · [Measure command delay](#measure-delay-at-the-owner-and-at-the-caller) · [Reuse HTTP](#reusing-an-http-client) · [Reconcile a write](#when-a-write-has-no-usable-reply)

## Reconnecting a consumer

Give the owner a way to stop retrying. Test loss during work, the first value on rejoin and shutdown while retrying. Check that a callback from the old connection cannot change the new one.

| Consumer | First useful operation after reconnect | Keep across attempts |
| --- | --- | --- |
| [BLE subscriber](../Examples/AirBle/README.md) | Discover the characteristic, subscribe again and read the current value, even on a quiet link. | The peer selector for this watch. Tag copies of callback data with the attempt so the owner can discard late work. |
| [Live display](../Examples/AirStation/snapshot.hpp) | Check the sender boot and reading ID before claiming freshness. | The age of a repeated observation. |
| [WebSocket recorder](../Examples/Control/Wifi/Flow/README.md) | Check the sender boot and oldest pending row against stored history. | The last durable result. Reconcile a lost reply before considering another START. |
| [Controlled output](../Examples/ConnectedLight/README.md) | On disconnect, clear the command if it still belongs to that session. Require fresh input on rejoin. | The rules for ordering, expiry and takeover. |

The BLE test name selects an advertiser on the bench and provides no authentication. For private data or control, [resolve the peer and check its grant](Security.md#where-identity-comes-from). When saving readings from several devices, include device identity, boot and sequence. A new connection can carry another copy of the same reading. [Preserve its original age and any outstanding fault](../Cpp/Delivery.md#keep-the-last-success-through-a-retry).

### When can a viewer say live?

In a [host replay of the page](../Research/Connections.md#age-and-silence), the viewer remembered revision 4 at 800 ppm. After a restart, the monitor reported 1,200 ppm at revision 2 and raised a warning at 1,210 ppm on revision 3. The page still showed 800 ppm and *Live* until the counter reached 4 again.

1. **Select the reader.** Retire the old socket before closing it. Check the selected socket again when applying a result. A replaced timer on the same socket needs its own identity. [Deliver a late frame and a cancelled timeout](../Research/Connections.md#replacing-a-reader).
2. **Ask for current state.** Send a snapshot on connect or request one immediately. Label old data as historical and give the new reader its own first-reply deadline. Reset backoff after a valid answer. An empty or faulted snapshot can answer the request even when there's no fresh reading.
3. **Order revisions within a boot.** Clear the previous boot’s reading and warning on a new boot. A connection can scope the counter if every restart disconnects the reader and each replacement starts with current state. For a relay that spans restarts, carry the producer’s boot ID.
4. **Track silence separately from sample age.** If updates have a promised cadence, mark the view stale on silence and retry. Otherwise poll for current state when needed. A [delayed frame](Tasks.md#what-if-a-viewer-falls-behind) can arrive seconds after its [age was encoded](../Research/Connections.md#age-and-silence).

[Try a real browser on loopback](../Research/Connections.md#first-reply). Four seconds after the replacement socket opened, the original push page called the old 907 ppm reading live. The [example panel](../Research/Viewer/panel.mjs) labeled it *refreshing* until 892 ppm arrived with the warning active. Leaving the socket open but silent then exercised a different timer from the one for a missing first answer.

### Which end is ready?

Try booting without the access point as well as disconnecting after the first reading. A blocking join at startup can delay unrelated services indefinitely. [Follow the order of the air monitor startup](../Examples/Composition/GrowingAnApp.md#what-if-the-access-point-is-absent-at-startup) and decide which parts should work offline.

- **BLE offline.** Start local sampling and settings without waiting for a Wi-Fi lease if they must work offline. With Wi-Fi unconfigured, [20 BLE reads on the C6](../Research/Connections.md#offline) matched. All four resets preserved the setting and cleared the last edit result. Read the active value on rejoin. Also test a configured but unreachable AP.
- **BLE shutdown.** In the [repeated subscriber test](../Examples/AirBle/README.md), local STOPPED arrived while the publisher still reported connected. Check the remote end independently if the caller's promise includes it.
- **WebSocket startup.** Sending an upgrade on the Pi can precede the device's connection callback. In [the handoff test](../Examples/ConnectedLight/README.md), waiting for one application reply before reading HTTP made the observations comparable.
- **Wi-Fi interruption.** The [test peer](../Examples/SocketClient/peer.py) needed to accept the replacement while the old TCP connection still appeared open.

## When several connections share a feature

### One reading, several consumers

1. **Assign the sequence once**, even if the recorder is full. Copy the reading and outstanding fault together under the same lock. Release the lock before calling the BLE stack or sending HTTP responses.
2. **Give each reader its own delivery policy.** In the [combined C6 run](../Examples/Control/Wifi/Coexist/README.md), a six-slot recorder reported four gaps while the one-slot BLE publisher and HTTP display kept updating. [Stall each consumer independently](Tasks.md#how-long-is-a-slot-occupied).
3. **Bound retries.** On the [combined publisher](../Examples/Control/Wifi/main/ble_latest.cpp), a rejected notification gets at most three retries of the newest state. Recalculate age from the original timestamp. Cancel pending work when the subscription or session ends. A successful local submission alone cannot prove delivery. Provide a way to [read the current state again](../Examples/AirBle/README.md).
4. **State who can finish the batch.** The [sensor history](../Examples/Control/Wifi/main/history.hpp) accepts offers and completion from one synchronous sampler. If a completion can outlive a batch, identify that batch and reject late work before changing shared state. A boot ID, a connection attempt and a batch ID have different lifetimes.

### One BLE read, several fragments

The offline settings record fits in one 14-byte reply. For larger values, [change the sample between fragments](../Research/Connections.md#long-reads) at ATT MTU 23. The S3 received 100 bytes with the old generation and the new warning. Re-encoding under a lock for each callback still allows the sample to change between callbacks.

For one sequential reader, [capture the bytes at offset zero](../Research/LongRead/frames.hpp). Keep them through continuations, replace them on the next read and clear them on disconnect. Interleaved reads need separate storage or a simpler protocol.

On this ESP-IDF 6.1.1 NimBLE path, [append the full value](../Research/LongRead/append.inc) each time. The stack applies the offset. Applying it in the callback too returned only 56 bytes with a successful completion. Check exact bytes on this read and the next, including [lengths near a fragment boundary](../Research/Connections.md#length).

### Several controllers, one output

**Commit a connection once.** Keep an incoming handle and proposed session local until the application accepts them. A rejected connection cannot advance the live peer's session. Recheck network generation before applying work, even when the address has changed back.

**Give one owner the final decision.** Check session, ordering and age again when applying the command. In [ConnectedLight](../Examples/ConnectedLight/README.md), the 250 ms lifetime starts at receipt of the first WebSocket fragment or entry to the BLE write callback. A command of zero is still current until it expires. A failed reply after application leaves the sender uncertain. Decide how it will reconcile the result before retrying. [Compare two takeover policies](../Examples/Composition/README.md#change-one-requirement).

**Let the output expire independently of network waits.** In [the interruption trial](../Examples/ConnectedLight/results/interrupt-peer.txt) the remote S3 central rebooted and the command expired while the connection still appeared live. A status read should report what the driver has applied without advancing the timer.

If an expired ON is immediately replaced by another ON, choose whether the application requires an intervening OFF. The [C6 test](../Examples/ConnectedLight/DeviceTest/check.cpp) checks the write order. Measure at the pin for a pulse-width requirement. Keep blocking drivers and logging outside critical sections.

### Measure delay at the owner and at the caller

| Where | What to measure | Why |
| --- | --- | --- |
| Receiving device | Time between **accepted** writes for a renewable command | [Thirty successful renewals](../Examples/ConnectedLight/Bench/README.md#evidence) still allowed six expiries in one run. A reply confirms an earlier decision. |
| Timer callback | Actual callback gaps while the output is active, separately from the largest gap since boot | A 5 ms periodic timer requests execution. Check when it ran. |
| Sending peer | Round trips and number of commands issued | A caller that waits for each reply can issue more commands when the link speeds up. |

On a [C6 with a shared radio](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/coexist.html), repeat timing tests with BLE and Wi-Fi active together. For small WebSocket replies, [measure TCP_NODELAY on a fresh socket](../Examples/SocketClient/README.md#small-commands-and-tcp_nodelay). In [one combined test](../Examples/ConnectedLight/Bench/README.md#traffic-during-a-local-hold) the median refusal time fell from 102 to 30 ms. One reply still took 837 ms.

## Reusing an HTTP client

### What are you trying to save?

Compare complete requests under the actual schedule. Count new connections separately from requests. On a one-second [display poll](../Examples/AirDisplay/README.md#compare-new-and-persistent-connections), retaining TCP cut connection events from 475 to 42 over 480 attempts per policy. Median open and send fell by 23 ms, but median successful GET stayed near 245 ms. This display releases the HTTP server slot between polls. On [consecutive HTTPS writes](../Examples/OfflineStorage/Burst/README.md#measured-on-the-c6), reuse reduced the median from 514 to 248 ms and freed less heap between calls. Use the decision that fits the traffic.

A lease, a successful application response and a fresh observation are three milestones. [After a disconnect](../Examples/AirDisplay/Reuse/Recovery.md), one client obtained a new live value 4.989 seconds after the command and failed on the very next poll. Keep the last value visibly stale or offline until you can validate the replacement. Test a second request on the recovered transport.

### A response ends early

In the low-level ESP-IDF 6.1.1 HTTP client, fetching headers can also cache response bytes. For the manual open, fetch, read and close sequence, bound reads and validate the response length. When abandoning a response, close the connection and call [`esp_http_client_clear_response_buffer`](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/protocols/esp_http_client.html) before reusing the handle. Retire the handle if cleanup fails.

Test a failure followed by a **different, valid** response on the same handle. In [AirDisplay](../Examples/AirDisplay/README.md), returning early after a 503 left an unread body. The next poll showed bad data and a later poll triggered an assertion. The [updated worker](../Examples/AirDisplay/main/main.cpp) closes the transport and explicitly clears cached bytes between polls. The [fixture](../Examples/AirDisplay/fixture.py) also exercises truncated and oversized bodies.

### A request exceeds its deadline

Decide whether a timeout limits one wait or the entire operation. On the [round display](../Examples/AirDisplay/README.md#how-long-can-an-http-poll-take), two HTTP replies took more than 2.25 seconds each with a 1.2-second client timeout. [ESP-IDF can read a partial body again](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_http_client/esp_http_client.c#L2190-L2201). A small maximum body size bounds memory. It cannot guarantee how long another task must wait. If a result has a deadline, track elapsed time across all phases, reject late results and keep time-critical work independent of the blocking call.

### When a write has no usable reply

For a write, distinguish failure to receive an acknowledgement from a server rejecting the change. In the [C6 HTTPS test](../Examples/HttpsSample/README.md), the Pi stored a sample before delaying the reply. A retry with the same key and payload returned the original result. The Pi also stored another sample whose reply was too large for the client. Rejecting a response cannot undo a remote write. Decide which outcomes are retryable and how an uncertain result will be reconciled before adding retries.

If uploading must not delay sampling, keep a [synchronous request](../Examples/HttpsSample/main/transfer.hpp) inside one [bounded worker](../Examples/Control/Wifi/Upload/main/upload.cpp). Give it an independent queue and copy the reading before returning. Distinguish a full queue, no destination, cancellation during a transfer and a completed transfer with an unusable reply. The [three-board run](../Examples/Control/Wifi/Upload/README.md) exercised each. Count pending and in-flight work separately before reconciling totals.

For example, [follow one upload](../Examples/Control/Wifi/Upload/README.md#reply-lost-after-storage). The Pi stored reading 4. The C6 rejected the 128-byte reply and confirmed reading 5. Compare [the IDs at each stage](../Examples/Control/Wifi/Upload/results/delivery.html) once the worker drains. Record offers, admissions, remote writes and confirmations separately. The fixture deduplicates within one sender boot and batch. [Clearing and restoring the same address](../Examples/Control/Wifi/Upload/README.md#cancel-a-write-in-progress) invalidated the pending retry. The original write had already reached the server.

For a running monitor, [compare the log with the receiver](../Examples/RoomMonitor/Archive/README.md#account-for-one-boot) by boot and sequence. A fast worker can print its result before the sampler prints the offer. Keep sensor faults alongside the sequence log. A sensor that produced nothing for a minute can still have a perfect delivery count.

Count queue refusals separately from missing confirmations. During the [slow receiver experiment](../Examples/RoomMonitor/Trial/Bench.md#which-readings-survived) ten failed jobs had matching stored rows and six refused offers never reached the receiver. When SQLite was locked, four failed jobs really were missing. Use a stable identity across retries and record enough at each end to tell those cases apart.

**Test both sides of the commit.** In [the paired retry trials](../Examples/RoomMonitor/Trial/Retry.md), skipping a retry when other work was waiting let the Pi store five more readings when replies arrived late. When the Pi refused work before committing it, the same change lost four readings. Queue depth tells you how far behind you are. Only the receiver can tell you what it stored. Pick a retry budget, document the loss you accept and keep the same identity and payload on a retry.

A queue absorbs a slow worker only while it has space. A worker that fails fast can drain it all through an outage. In the same experiment, seven conversions passed through an almost empty queue while Wi-Fi was down. None reached SQLite. For history that must survive disconnection, retain unconfirmed work until a matching receipt or an explicit expiry. Plan capacity, overflow, peer changes and reset recovery separately.

### A certificate check fails

Test certificate handling with a known-good request, a deliberate mismatch and another good request. Preserve the SDK error domain and any available verification flags separately. In the [first run](../Examples/HttpsSample/README.md), a zero flags field accompanied a failed certificate check. Do not infer success from a missing diagnostic. The test clock, temporary trust root and in-memory server are bench fixtures.

## Check a change offline

From the workspace root, run `./Research/Viewer/check.sh` for reader replacement, `./Examples/AirBle/check.sh` for subscription and stop, `./Examples/ConnectedLight/check.sh` for ownership and expiry, or `./Examples/Control/Wifi/Upload/check.sh` for uploads. These checks exercise host code and replay recorded evidence. Use the [bench setup](../Examples/Bench/README.md) for new device measurements.
