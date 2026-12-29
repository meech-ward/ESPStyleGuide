# State, events and commands

[Handbook](../Handbook.md) · [Ten-minute guide](../STYLE_GUIDE.md) · [Network recovery](../Idf/Connections.md) · [Composing an app](../Examples/Composition/README.md)

Ask what someone arriving late should observe. A display can immediately show 58 mV. A recorder joining now might want only the samples produced after it starts. If the next two readings are both 60 mV, the recorder has two events. The display may need one redraw.

| Need | Native starting point | Question to answer |
| --- | --- | --- |
| Current state | A value or optional owned by the feature | Can an old snapshot be read after a failure? |
| Each event | A bounded buffer for the reader that needs it | What can be lost, and who can detect it? |
| A command | A result from the operation | Does success mean accepted, applied or saved? |

Choose the interface by what the consumer can lose. The [connection examples](../Examples/Connections.md) share a snapshot across HTTP and BLE, and share command acceptance across BLE and WebSocket. The recorder needs an ordered queue and acknowledgements. Name the point of completion so callers know whether a result means submitted locally, observed by a peer or committed to storage.

## Keep the last success through a retry

A call to read the sensor can return `std::expected<Reading, Error>`. The screen can have both a reading and an error. Model those as separate facts in one named snapshot. A retry clears the current attempt's outcome. The outstanding fault stays visible until the next valid reading. Preserve the original acquisition time. This [three-board test](../Examples/Control/Wifi/Recovery/README.md) caught HTTP and BLE disagreeing when they each constructed that answer differently.

The [host lesson](../Examples/Lessons/README.md#one-sensor-two-readers) exercises the [same history type](../Examples/Control/Wifi/main/history.hpp) as the firmware. Compare what two callers should read.

| Caller | Tempting shortcut | Consequence | Better choice |
| --- | --- | --- | --- |
| Display | Read `front()` | A slow recorder makes the screen stale. | Copy `latest()` and its fault. |
| Recorder | Read `latest()` | Two equal values can hide an entire missing interval. | Read `front()` and acknowledge its sequence after storage. |
| Fault indicator | Read `progress().error` | Starting a new batch looks like recovery. | Use `latest().error` until a fresh value arrives. |

A screen that reads `latest()` twice could combine a value from one sample with the fault of the next. In the [real publisher](../Examples/Control/Wifi/main/main.cpp), take one small copy under the lock. The caller can send it after the lock is released.

<!-- excerpt: ../Examples/Control/Wifi/main/main.cpp -->
```cpp
history::Latest snapshot() {
    const std::lock_guard lock{commands.mutex};
    return recorder.latest();
}
```

A recorder needs one more distinction. Five consecutive IDs can account for all five readings produced and still hide four requests that never produced a value. Record the attempts if outages matter. Track unknown outcomes separately when a reset prevents reconciliation. [Inspect the recorded attempts](../Examples/Control/Wifi/Recovery/Run2/history.html).

## Count conversions once

A teacher wants a warning after [two consecutive high readings](../Research/Delivery.md#two-readings). Advance the count where the sampler records a fresh conversion. Give the page and BLE reader one snapshot of the result. Try this sequence with a limit of 1,000 ppm.

| Input to the owner or viewer | Count | What the viewer shows |
| --- | ---: | --- |
| Conversion 7 reports 1,000 | 1 | One high reading |
| The page refreshes and receives 7 again | 1 | One high reading |
| Conversion 8 also reports 1,000 | 2 | Warning |
| Reapply 1,000 or reject 399 | 2 | Warning |
| Confirm 900 | 0 | Waiting for the next conversion |
| Conversion 9 reports 950 | 1 | One high reading |
| The sensor fails | 0 | Unavailable, with the last good reading labeled as old |

A low reading clears the warning immediately. A confirmed change starts counting from the **next** successful measurement. A failed edit leaves the applied rule alone. Keep [persistence uncertainty](Results.md#separate-the-command-from-the-setting) visible even when the next request is rejected.

**Test zero twice.** With warnings disabled, decide what to show before the first sample and during a fault. The [reference](../Research/Delivery.md#two-readings) shows *unavailable* in both states and shows the disabled setting separately. The assignment specified the fault behavior and left startup open. These two cases accounted for the only differences across twelve versions in the host trace comparison.

### Which changes invalidate an edit?

A user types 900 while a room monitor keeps sampling. The next conversion should leave the draft usable. A BLE change to the same setting should invalidate it, even if another edit later restores the original value.

Give the setting its own revision. [Room Monitor](../Examples/RoomMonitor/README.md#trace-an-edit) sends the observed boot and revision alongside the proposed limit. A new conversion advances only the reading sequence. A confirmed or uncertain write advances the settings revision. The boot token keeps an old draft at revision one from applying after a restart. [On the C6](../Examples/RoomMonitor/Trial/Bench.md#can-a-stale-tab-overwrite-a-new-boot), sending revision one from the previous boot returned a conflict. A fresh request still reported 1,000 ppm at revision one.

Keep the state lock short. In the [overlap test](../Examples/RoomMonitor/Tests/check.cpp), flash pauses while a new measurement and then a sensor fault arrive. The writer commits only the setting fields to the current state. Replacing the whole snapshot would erase the fault.

When a report needs the rule that evaluated a reading, return both from the same operation. [Room Monitor records the measurement and copies the state](../Examples/RoomMonitor/main/service.hpp) under one lock. It offers the reading and prints the report after releasing the lock. In the [application test](../Examples/RoomMonitor/README.md#run-the-application-entry-point), a 450 ppm edit arrives during the offer. Reading the revision again would attribute the earlier 400 ppm decision to the new setting.

## Decide what a slow reader loses

When sharing a source, document when each reader joins, whether it sees a replay, what happens at capacity and how it leaves. Test two readers with different speeds. If a sample can be lost upstream, describe that separately. A successful local drain covers only the samples that reached it.

The [meter lab](../ESPStateLab/README.md) keeps the intact prefix and ends that recording on overflow. A graph can continue when it can show the gap. A display that only wants the latest value can skip intermediate readings. Include the sample identity when two consumers need to compare what they received. In the [air monitor](../Examples/AirStation/History/scd40/README.md) the display received four readings missing from the recording. Count a retry of the same identity and payload once. Treat a changed payload under the same identity as a conflict.

### Count the last event too

When completeness matters, count losses at the first point that can drop a sample. If the reader needs to locate gaps, number samples before that handoff. Deliver the session start and exclusive end reliably, even when the data queue is full. For an ordered stream with no duplicates, check `delivered + lost == end - first` after draining. Define how wraparound works for a long session. The [queue test](../Research/Language.md#command-comparison) loses the finish message when it shares a full queue. On [two S3 cores](../Research/Board/main/delivery.cpp), the reader also saw a valid finish after eight missing samples. A finish message alone cannot establish completeness. Confirm final writes and flushes separately before claiming the recording was saved.

## Keep the last reply available

The recorder commits reading 4, then restarts before the writer hears back. [Follow the retry](../Examples/LoRa/Delivery/README.md#follow-reading-4). Keep the identity and effect in the same saved record. Repeating the same request returns its recorded result. Retire the front item only after confirming that operation and saving the removal. Decide [who may confirm a save](../Idf/Security.md#who-may-retire-the-front-item) before trusting a peer with that decision.

The last reply can go missing too. Keep the listener available through the sender’s retry window or arrange a time to resume. On [two Wio radios](../Examples/LoRa/Pair/README.md#two-radios-on-the-bench), each listener delivered eight requests and answered a ninth transmission without applying the final request twice. The [HaLow to LoRa comparison](../Examples/LoRa/Delivery/README.md#what-carries-over) reused the queue and ledger. The timing belongs to the link.

## Enforce the deadline without a peer

For a time-sensitive command, define when its lifetime starts. In the [dial example](../Examples/Control/README.md), a request arriving at 10 ms and accepted at 30 ms expires at 260 ms. The 20 ms in the local queue count against its 250 ms lifetime. A duplicate cannot renew the command. A disconnect from an old connection cannot clear a newer connection’s value. When a separate task enforces expiry, give it the accepted value and its timing information together. Have the host test and the task use [the same expiry decision](../Examples/Control/control.hpp). Cover the last valid instant, the boundary and a long run without reconnecting.

**Test silence while the transport still appears connected.** Hold back the end of the next message or restart the sender with the output active. Observe the output separately from acknowledgements. In the [WebSocket example](../Examples/Control/Wifi/README.md) the receiving task was still waiting for the final bytes when a separate task cleared the LED. In the [BLE example](../Examples/Control/Ble/README.md) a local timer cleared the output before the receiver observed the peer disconnect. A deadline measured from complete receipt cannot detect a command that was already old on arrival. In the [sustained Wi-Fi test](../Examples/Control/Wifi/README.md#sustained-led-control), the sender waited for a slow reply and missed the next updates. Measure the gap between receipts on the device alongside round trips on the sender.

## Decide who can replace a writer

For multiple command sources, decide who can displace whom and what the old connection may do afterwards. A [short-lived command](../Examples/ConnectedLight/main/light.hpp) carries its original receipt time. Reassembly, queuing and retries must spend the same time budget. A status reader should observe expiry without being responsible for making it happen. Test zero, expiry, a late disconnect and the first command on a replacement connection.

Give each piece of state the right lifetime. A [desk sign](../Examples/ConnectedLight/main/sign.hpp) has one short-lived claim and two longer-lived connections. An accepted zero holds the sign dark. Expiry clears the optional claim and leaves both sequence numbers alone. A rival may now retry its refused number, while the previous holder's duplicate still fails. The [dial](../Examples/Control/control.hpp) has one active writer and needs only one sequence. Keep these different rules local. Reuse the parser and wire encoding where the meanings agree.
