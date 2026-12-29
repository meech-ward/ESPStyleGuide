# Durable archive host checks

Run `./check.sh` here with a C++26 compiler. Use `SANITIZE=1 ./check.sh`
to enable AddressSanitizer and UndefinedBehaviorSanitizer. Each scenario
gets a fresh process. No device or network is needed.

The test compiles [the two workers](../main/durable.cpp), [the PUT
implementation](../main/request.hpp) and [FlashRing](../../OfflineStorage/FlashRing/flash_ring.cpp).
The fake partition keeps programmed bytes when a write reports failure.
Reopening the real ring checks what the next boot would see.

| Scenario | What the test checks |
| --- | --- |
| `startup` | Missing storage, cleanup after each queue and task creation failure, and refusal of a second start. |
| `foreign`, `read-error` | A different destination or unreadable oldest record stops dispatch and preserves the head. |
| `full` | A sixth offer fails immediately when five are pending. A full ring rejects those five later and keeps the oldest reading. The test checks one inbox rejection and five flash rejections separately. |
| `append-error` | A commit can reach flash even when the call fails. The worker stops before sending. |
| `ack-intent`, `ack-latch` | A failed retirement never increments `sent`. Reopening retains the head after intent and removes it after the final latch. |
| `certificate`, `refused`, `bad_reply`, `setup` | A TLS verification failure, HTTP refusal, wrong ACK or failed client allocation keeps the head. Each case recovers on both the original route and a new address. |
| `retry` | Six readings from two boots take 15 PUTs. The oldest survives a lost response, repeated 503s, a wrong ACK, a link change during a valid ACK and a local receipt queue timeout. |

The retry script checks the path, body and persisted head at every PUT.
It checks transport and HTTP 503 delays through the 15 s cap. A new
reading arrives during the first PUT, before the receipt reaches the store.

## When the receiver recovers

After a refusal, setup error, certificate failure or wrong ACK, the
uploader keeps the oldest record and checks for a route change every
500 ms. The last issue stays visible through the next PUT. Only a matching
receipt on the current connection permits release. A persistent problem
still blocks later records, even though the worker keeps trying.

- On the same route, HTTP 500 followed by success takes one wait of 120
  polls. Three successive HTTP 409 replies each start another 120 polls.
  All four attempts refer to the same record. Only the last succeeds.
- Changing the address after four polls wakes the sender for another
  attempt. A new connection generation at the same address also works.
- A completed wait on the same generation prints one `RETRY` row with
  the original boot, sequence and measured microseconds. The fake clock
  adds one late 10 ms tick per wait, so the test expects 60,010,000 µs.
  A generation change even on poll 120 suppresses that row.

The queue fake runs the uploader when the store drains its inbox and
yields after each head. This exercises one deterministic ordering.
Preemption, actual delays, TLS negotiation, torn writes and power loss
still need separate tests.
