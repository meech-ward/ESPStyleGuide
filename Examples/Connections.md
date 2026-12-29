# What should survive a disconnect?

[Examples](README.md) · [C++ guide](../STYLE_GUIDE.md) · [ESP-IDF guide](../ESP_IDF.md)

Start with the caller. A gauge can skip observations, a recording must show a gap and an expired command must stay off. Each of those requirements has two working clients or two transports in this workspace.

| Caller | C++ interface | On reconnect | Completion |
| --- | --- | --- | --- |
| Live display or subscriber | [`air::Snapshot`](AirStation/snapshot.hpp) accepts `std::expected<Report, State>` | HTTP polls again. BLE discovers the characteristic, subscribes and reads it. An explicit EMPTY clears the previous identity, including when it reports a sensor fault. Transport loss preserves the old value and its age. | A current reading with a known age, or an explicit waiting, stale, offline, invalid or sensor state |
| Ordered recorder | [`History<N>`](Control/Wifi/main/history.hpp) exposes `front()`, `acknowledge()` and `progress()` | Confirm the same boot, reread the oldest unacknowledged item and compare the stored payload. Keep the original batch. | Reconcile offered IDs and missing rows separately from requested conversions. [Record failed attempts](Control/Wifi/Recovery.md), including zero readings. Sender RAM is volatile. |
| One active dial, 250 ms | [`control::Control`](Control/control.hpp) returns `std::expected<Command, Rejection>` | Clear the old output. Require a new request on the current connection. | Acceptance, GPIO readback and expiry are separate observations. A duplicate cannot renew a command within one session. |
| First accepted writer, 500 ms | [DeskSign](ConnectedLight/main/sign.hpp) keeps a sequence per open connection | A connection starts without a claim. An expired claim releases the output to either connected peer. | An accepted zero holds the sign dark. A refused request can retry its number. An accepted number stays spent until reconnect. |
| Preview or audio | [Sense streaming](SenseStream/results/README.md) owns frame buffers and reports drops | Start a new stream explicitly. Return every borrowed frame on cancellation. | A delivered frame or a counted loss within the capture window |

## One example of sharing

The HTTP parser and BLE decoder feed the same value type. The [host test](AirBle/check.cpp) exercises both paths with a common 32-bit ID, then a full HTTP boot ID. BLE carries the low 32 bits. Never silently merge those identities across transports. Each consumer owns a snapshot and serializes its updates.

```cpp
air::Snapshot display;
// Feed one result at a time from the current connection.
display.update(air::parse(http_body), request_started_ms);
auto state = display.state(now_ms);
```

The subscriber calls `display.update(bench::decode(bytes), received_ms)` on its own snapshot. Querying `state()` later lets an old reading become stale even when no packet comes in. A second copy of the same reading cannot move its age backwards. The caller must discard completions from a retired connection before updating a snapshot. A boot ID identifies a sequence of measurements. An attempt number identifies which callbacks are still relevant.

## When a file, a preview and a command share a link

Give the three callers different completion rules. A single connection flag cannot tell them what they need to know.

- **File.** Reopen the job by identity. Check the receiver’s offset against what you offered. The [4 MiB upload](HaLow/Bridge/Resume/README.md) resumed at 192 KiB after the sender had confirmed only 128 KiB.
- **Preview.** Return a credit after the receiver consumes the whole frame. When the budget is full, skip the new frame. [At 40 KiB per frame](HaLow/Bridge/Video/README.md), keeping one outstanding cut the delivered frame rate and protected the command deadline in both runs.
- **Command.** Keep the [receiver’s own deadline](Control/README.md). In the overloaded split-socket trials some commands still arrived late. Receipt and permission to act are separate decisions.
- **Audio.** Measure what would actually play. [One 140 ms pause](HaLow/Bridge/Audio/README.md) lost no packets, but seven missed their 20 ms slots. Size a buffer for the delays you choose to absorb and expose longer gaps to the user.

These tests use Linux endpoints on an isolated radio link. Check the real MCU’s stack, heap, queue capacity and scheduling separately. [Sense streaming](SenseStream/README.md) and [preview under load](Preview/README.md) are the board examples.

## When is the handshake over?

Writing an acknowledgement tells you what the local transport accepted. The peer might already have sent a retry. A [C6 meter](Power/README.md#when-the-second-frame-is-another-configuration) sent a second 14-byte configuration before the first 25-byte measurement in seven of 40 trials. Reading 25 bytes immediately consumed parts of two messages.

Read the header first when the protocol still permits several message types. Let the session owner decide whether a repeat is allowed, compare its contents with the configuration already accepted and bound retries. Once a measurement has arrived, a new configuration would change the meaning of the recording. End that trial. [Test both sides of this transition](Power/test_powerbread.py) and retain incomplete attempts separately from complete recordings.

A new process can also encounter a peer still waiting for the old one. Closing a USB port without acknowledging the configuration caused [four failed starts](Power/README.md#what-if-the-recorder-closes-without-stop) after reopening. A bounded retry belongs to the startup phase. Once data begins, keep any gap visible and restart the recording separately.

## Test matrix

Run `./check.sh` from the workspace root for host tests and offline device replay. Builds, flashing and live experiments are separate operations.

| Path | Evidence on the bench | Remaining work |
| --- | --- | --- |
| [Outbound socket](SocketClient/README.md) | Fragmented messages, silent peer, refused upgrades, replacement connection before the old socket closed, repeated exchange and idle heap checks | TLS, slow or hostile upstreams and overnight traffic |
| [Competing controllers](ConnectedLight/README.md) | Wi-Fi loss during a BLE hold, stale remote commands after release and local expiry before BLE loss was detected | Long radio outages and energy cost |
| [Local BLE before Wi-Fi](ConnectedLight/Bench/LongBle/README.md) | Repeated reconnects, duplicate refusals, idle after each connection and comparison with C6 counters after DHCP | Power interruption during a write |
| [Concurrent traffic](ConnectedLight/Bench/README.md#traffic-during-a-local-hold) | Timed competing requests, HTTP reads and BLE writes with both TCP settings | Equal offered load and packet-level attribution |
| [Concurrent claims](ConnectedLight/Bench/README.md) | Held zero, two live writers, delayed fragments, expiry with the holder still connected and a late non-owner close | Fairness, authenticated access and reboot-spanning requests |
| [Four consumers of one sensor](Control/Wifi/Upload/README.md) | Delayed response while commanding the LED, destination change during upload, upload overflow, recorder overflow and reconnect | Reboot-safe identities, persistent upload storage and production authorization |
| [HTTPS PUT](HttpsSample/README.md) | A timeout after storage, deduplicated retry, 503, oversized response, refused certificate and next successful connection | Durable idempotency keys, authentication, reset between retries and normal device clock synchronization |
| [Sensor recovery](Control/Wifi/Recovery/README.md) | Two injected failures after real samples, retained age and fault, interrupted commit, resume, fresh readings and [I²C cleanup](Control/Wifi/Recovery/Nack.md) | Physical disconnection, brownout and recovery timing |
| [Combined C6 sender](Control/Wifi/Coexist/README.md) | BLE continued through an active Wi-Fi disconnect. Pausing recording exposed four gaps. A separate BLE pause skipped an older value and read the latest on return. A [fixed name](Control/Wifi/Coexist/README.md#a-watch-that-survives-a-sensor-reboot) allowed discovery after a reset. | Faster producers, multiple subscribers, sustained interference and power consumption |
| [BLE GATT readings](AirBle/README.md) | Missing publisher at startup, overlapping commands, repeated link drops, subscriptions and reads, missing notifications, stale timer, stop during scan, connection setup and retry, C6 reset with Sense running | Congested radio, several subscribers, phone backgrounding, pairing and bonding |
| [HTTP latest reading](AirDisplay/README.md) | Real Wi-Fi loss with retained age, fresh recovery, SPI completion. A fixture covers malformed, empty and sensor-error replies. [Delaying headers and bodies](AirDisplay/README.md#how-long-can-an-http-poll-take) produced different outcomes. | [Physical gestures passed separately](AirDisplay/README.md#guided-touch-and-color-check). Touch while the network stalls and field power loss remain open. |
| [WebSocket recording](Control/Wifi/Flow/README.md) | Four drops while the socket was active. The Pi retried the same row on the same boot. All 24 readings reached SQLite. The HTTP consumer observed 22. | Receiver power loss, long-term persistence, multiple simultaneous recorders |
| [Recording capacity](AirStation/History/scd40/README.md) | Pausing only the recorder gave the opposite result. The HTTP display observed every ID, including the four that overflowed the queue. | Flash-backed queue and write budget if loss on power failure matters |
| [BLE commands](Control/Ble/README.md) and [WebSocket commands](Control/Wifi/README.md) | Ordering, explicit zero, stale connections, expiry, rejoin and sustained command tests using onboard LEDs. Sustained Wi-Fi traffic exposed real expiries. | Bounded end-to-end command age under congestion. No physical actuator claim. |
| [TCP and WebSocket media](SenseStream/results/README.md) | Backpressure, cancellation and recovery with test material | Longer simultaneous acquisition and delivery under poor network conditions |

A protocol adapter owns its connection, callback context and cleanup. Let it expose a small operation such as watching the latest value, committing a row or applying a command. Add shared code when a second client needs the same observable outcome and failure behavior. The [guide](../ESP_IDF.md) covers the task and ownership constraints.

The lab assumes trusted clients. HTTPS verifies the server. The present services do not identify user accounts. Before real accounts, private media or external exposure, follow the [dedicated review milestone](../Research/README.md#dedicated-security-review).
