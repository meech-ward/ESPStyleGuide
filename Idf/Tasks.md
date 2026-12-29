# Tasks, queues and callbacks

[ESP-IDF guide](../ESP_IDF.md) · [Portable ownership](../STYLE_GUIDE.md#give-work-an-owner-and-an-end)

What should the producer do when a consumer falls behind? Decide what it can release, how long it can wait and what the caller will learn about any loss.

[Choose a handoff](#handoff-between-contexts) · [Size a queue](#how-long-is-a-slot-occupied) · [Recover a missed update](#what-if-a-viewer-falls-behind) · [Check interrupt code](#interrupts-and-atomics) · [End a callback](#callbacks-and-lifetime) · [Stop a timer](#stopping-a-timer)

If queued work must survive process restart, give [persistent storage](OfflineStorage.md) an owner and define when the caller may rely on a save. Check the RAM queue, flash capacity and receiver separately.

## Where to measure stack

Use compiler frame sizes to choose what to exercise. [Room Monitor's C6 build](../Examples/RoomMonitor/README.md#choose-which-stacks-to-measure) gave the HTTP reply function a 1,088-byte frame and the HTTPS request function a 448-byte frame. The latter still calls TLS. Record each task’s low point after its deepest failure and recovery paths before shrinking a stack. Inlining can move costs between functions on the next build.

In [the mixed hardware run](../Examples/RoomMonitor/Trial/mixed/expected.json), the C6 reported minimum free stack of 4,028 bytes on the sampler and 4,244 bytes on the uploader through reading 74. The [HTTP snapshot](../Examples/RoomMonitor/Trial/mixed/api.json) reported 4,648 bytes. In a [separate station outage](../Examples/RoomMonitor/Trial/Retry.md), the NimBLE callback reported 4,528 bytes free at its low point on a 6,144-byte host stack during two saves. Measure inside the task you intend to size. Recheck on uncommon paths such as a flash erase before reducing its budget.

## When a task cannot start

Decide which features can run independently. Check the failure behavior of the startup helper as well as its signature. In ESP-IDF 6.1.1, `nimble_port_freertos_init` aborts if it cannot start the host task. [Room Monitor](../Examples/RoomMonitor/main/ble.cpp) uses `esp_nimble_enable` so [startup](../Examples/RoomMonitor/main/main.cpp) can report the failure and continue sampling. It keeps the service alive because partial initialization may already have registered callbacks. It makes one startup attempt per boot. [The host fixture](../Examples/RoomMonitor/BleTest/peripheral.cpp) checks the error and the duplicate start.

## Handoff between contexts

Start with a short path from the producer to the owner. Name the execution context. An interrupt, a timer task and an application task have different constraints.

| Need | First choice to examine | Check |
| --- | --- | --- |
| Display wants the latest sample | A one-slot FreeRTOS queue with overwrite and a receiver-owned snapshot | Is replacing the pending item acceptable? |
| Consumer needs every sample | A bounded FIFO checked on each send | Who reports a full queue, and can the producer wait? |
| Two clients need their own histories | One owner offers to each reader | Two consumers removing from one queue would divide the events |
| A task should wake and recheck a fact | A task notification | Does a count or a wakeup retain enough information? |

An overwrite queue holds the latest pending item. Receiving removes it. Keep the last displayed value with the display owner so later readers can still see it.

### What crosses the queue?

[FreeRTOS queues](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/system/freertos_idf.html) copy the configured bytes. For an item passed by value, check the queue item size and use a guard such as `static_assert(std::is_trivially_copyable_v<Reading>)` from `<type_traits>`. Byte-copying a `std::vector` cannot transfer its ownership. Copying a pointer still requires a lifetime rule. In interrupt context, use the documented ISR-safe operations and follow their wakeup rules.

The [HTTPS worker](../Examples/Control/Wifi/Upload/main/upload.cpp) receives a copy of a reading and the generation of the destination chosen for it.

<!-- excerpt: ../Examples/Control/Wifi/Upload/main/upload.cpp -->
```cpp
struct Job {
    Reading reading;
    std::uint32_t generation;
};
static_assert(std::is_trivially_copyable_v<Job>);
```

Startup calls `xQueueCreate(2, sizeof(Job))` and checks that the queue and worker exist before sampling. The sampler skips an offer without a stable destination. Otherwise it calls `xQueueSend(pending, &job, 0)` and counts either acceptance or a full queue. The worker may already hold one job while two more wait. The sampler never waits for an HTTPS response.

Run `./Examples/Control/Wifi/Upload/check.sh` from the workspace root to test the worker with a controlled scheduler and replay [what happened when the worker stopped for 17.5 seconds](../Examples/Control/Wifi/Upload/README.md#stop-the-worker-for-175-seconds). The fourth offer failed. The fifth reached the service, even though both measured 1,062 ppm. Check IDs to see the loss.

### How long is a slot occupied?

**Camera preview.** Bound the lifetime of a driver's buffer separately from the lifetime of a network write. In [the Sense stream](../Examples/SenseStream/results/README.md), a slow viewer stalled a socket write for over a second. Copying each JPEG into one of three fixed PSRAM slots let the camera reuse its buffer in milliseconds. Count the storage, copy time and dropped previews.

Count simultaneous users of the bytes. In [a request-driven preview](../Examples/Preview/README.md#follow-a-request) two viewers shared one 65,544-byte send buffer because one HTTP task finished each reply before starting the next. The camera held a separate snapshot. The server copied it under the camera lock, then released the lock before sending. With asynchronous sends, keep the bytes alive and unchanged through completion. A queued `std::span` alone cannot do that.

**Sensor history.** The [air recorder](../Examples/Control/Wifi/main/history.hpp) must explain every gap. Give each reading a sequence before the queue can refuse it. A latest-value reader must still see the new reading when that queue is full.

Size history for the time it takes to free a slot, including receiver stalls, durable writes and the acknowledgement. Allow for the existing backlog and test whether the receiver can catch up. Deliberately exceed that limit as well. In the [paired SCD40 test](../Examples/AirStation/History/scd40/README.md) a committed row still occupied the oldest slot until the receiver acknowledged it. Six readings fit. The display received the next four while the recorder lost them. [Repeat the pause experiment](../Examples/Control/Wifi/README.md#sizing-the-history-queue) before spending more RAM.

[On the Room Monitor C6](../Examples/RoomMonitor/Trial/Bench.md#what-did-keeping-flash-writes-synchronous-cost), one archive job took 9.519 seconds including its retry. The longest conversion interval through the same snapshot was 4.911 seconds. The sampler copied into a bounded queue with zero wait. It refused six offers. Choose this policy when staying current matters more than complete history. If every reading must survive overload or reset, decide where it will be persisted and what happens when that storage fills.

Have one task use the [recorder](../ESPStateLab/components/recording/include/recording/recorder.hpp). Look for upstream drops before promising a complete recording. [Count the last event too](../Cpp/Delivery.md#count-the-last-event-too) in case the stream ends before a gap becomes visible.

### What if a viewer falls behind?

**The server refuses work.** In a [host test](../Research/Delivery.md#refused-work), refusing one HTTP work submission hid an entire warning. The viewer saw the reading before the warning and the one after it cleared.

For a display that needs only current state, keep the newest revision separate from the flag that says a worker is scheduled. On refusal, clear the flag and retry with bounded backoff even if sampling stops. After sending, check for a newer revision before going idle. Synchronize that decision with publication so an edit during the send still gets a turn. Test a refused post followed by silence and [recovery on reconnect](Connections.md#when-can-a-viewer-say-live). If every transition matters, keep a history.

[Run the C++ owner](../Research/Delivery.md#refused-work). A refused post at 2 ms retries at 12 ms without another sample. Two changes during the send leave the warning *on* again. Comparing revisions catches the newer state even when the final label matches. The 125 ms budget limits queue admission. A send that already started needs its own limit.

**The task accepts work but stalls.** A [partial query](../Examples/Control/Wifi/README.md#what-delays-the-separate-display-request) delayed another request by over a second. In the other direction, [one C6 send](../Research/Connections.md#slow-reader) took 416 ms with a verified 200 ms timeout. The server started sending to the active reader 421 ms after starting the stalled frame. Measure the next reader’s delay and move work with a tighter deadline off that task.

Check byte counts for the header and payload. Continue a short write from the first unsent byte within the frame budget. If the frame cannot finish, remove that viewer from the send list even if requesting closure fails. Have the session owner finish cleanup. A new viewer reused the same descriptor in the C6 test, so check session identity before acting on delayed work.

### Interrupts and atomics

**Test atomic guarantees in the consuming firmware.** On ESP-IDF 6.1.1 the S3 Plus benchmark and C6 application report `std::atomic_uint::is_always_lock_free == true`. The Sense build with octal PSRAM enables the [S32C1I workaround](../Examples/SenseStream/README.md#why-the-dma-counter-uses-a-critical-section) and returns false on the same S3 compiler. Keep the workaround. The [microphone driver callback](../Examples/SenseStream/main/microphone.cpp) protects one counter with an ISR critical section. The task reads and clears it under the same lock. Keep the section short and free of logging or allocation. The [compiler probe](../Examples/Bench/atomics.py) uses the flags of each application's main file. A true result alone cannot establish ISR suitability.

## Callbacks and lifetime

Budget the service time separately from the reply time. In the [mixed BLE and WebSocket run](../Examples/RoomMonitor/Trial/Bench.md#which-writer-wins) one synchronous BLE save took 12.784 ms on the C6. A rejected stale write took only 0.124 ms there, yet its 61.013 ms GATT round trip was longer than any of the three successful writes. Move storage out of a callback when the measured time blocks other work for too long. Define how completion reaches the caller before adding the queue.

### Posting events

Use the [ESP event loop](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/system/esp_event.html) for occasional delivery to multiple handlers. It copies payload bytes and borrows the handler argument. Keep that argument alive at a stable address through the last callback.

Check [`CONFIG_ESP_EVENT_POST_FROM_ISR_SIZE`](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_event/Kconfig#L11-L37) even for task posts. With 6.1.1 defaults, payloads up to four bytes fit inline. Larger payloads require a heap allocation from a task and [fail from an ISR](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_event/esp_event.c#L1119-L1127). Disabling ISR posting moves every nonempty task payload to the heap.

### Releasing a handler argument

A connection attempt can end before its callback runs. Tag completions with the attempt that owns them. Checking the tag can reject stale data only while the context is valid.

1. Stop accepting new work.
2. Prevent future delivery through the documented SDK mechanism.
3. Account for handlers already running. Check whether queued work still refers to the context.
4. Release the context after its last possible use.

For a concrete example of copied events and stale attempts, follow the [BLE subscriber](../Examples/AirBle/README.md) through a stop while reconnecting.

### Stopping a timer

Default [ESP Timer](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/system/esp_timer.html) callbacks share a task. Keep them short. Check the dispatch method before selecting a queue operation. Copy borrowed data that must survive the callback and handle a failed transfer.

`esp_timer_stop` can return while a callback runs. Prevent restarts, then call [`esp_timer_stop_blocking(timer, timeout_ticks)`](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_timer/include/esp_timer.h#L250-L319) from the owner task.

| Result | What the owner can do |
| --- | --- |
| `ESP_ERR_TIMEOUT` in the owner task | Keep the context alive until the callback completes. |
| `ESP_ERR_NOT_FINISHED` from an ISR or another timer callback | The callback may still run. Defer release until the owner confirms completion. |
| Success in the owner task | Check `esp_timer_delete` before releasing the context. |
| The callback stops itself and sees `ESP_OK` | The callback is still running. Defer release. |

For an output deadline, [measure actual callback gaps](Connections.md#measure-delay-at-the-owner-and-at-the-caller) while other tasks are busy.
