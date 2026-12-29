# One-slot BLE publisher test

Run `./check.sh` in this directory. Set `SANITIZE=1` for AddressSanitizer and UndefinedBehaviorSanitizer. The test builds [the Wi-Fi publisher](../main/ble_latest.cpp) as a separate translation unit and decodes its packets with [the Sense wire format](../../../AirBle/main/wire.hpp). It needs a host C++26 compiler. It never contacts a board.

[The scripted host](check.cpp) drives the registered GAP, read and sync callbacks. Its fake queue copies bytes into one slot. The script selects when a host event or a timeout returns, so the assertions see the publisher's actual mailbox handling, retry logic and notification calls.

- Fail the first advertising attempt. Check the retry boundary at 249 and 250 ms.
- Read before the first sample, then report a sensor error with no reading.
- Offer two readings and an error before the next drain. Read the pending value and verify the subscriber still receives the newest reading with its original age and the later error. A temporary change from `xQueuePeek` to `xQueueReceive` in the read callback failed this check.
- Disconnect, acquire a reading, reconnect and resubscribe. Late callbacks from a different connection handle cannot cancel the active subscription.
- Fail both an allocation and the final sensor error notification. Require a new local submission without an intervening read. Retry after at least 50, 100 and 200 ms with a newly allocated packet and a recomputed age. The 50 ms host wait and scheduling can delay a retry.
- Verify replacement, exhaustion, age saturation at 65,535 ms, unsubscribe and disconnect. Only the newest observation for the same subscription can be retried. A failed final value remains readable after all retries. End with an update during a quiet 50 ms wait.

The last disconnect must report thirteen updates, six reads, six locally queued notifications, one skipped update, two superseded updates and nine failed submission attempts. A single update can account for multiple attempts. These counters cover the whole boot. The test does not simulate radio timing, scheduler latency, controller queue capacity or peer receipt. The firmware runs until reset. The test exits from its final scripted callback.
