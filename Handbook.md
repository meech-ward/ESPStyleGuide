# ESP-IDF C++ handbook

[Home](README.md) · [Ten-minute guide](STYLE_GUIDE.md) · [For agents](AGENTS.md) · [Example directory](Examples/README.md)

## Start here

1. **Read [the core guide](STYLE_GUIDE.md).** Start at the LED restore call. What should happen to a saved zero, a missing key and a failed read?
2. **Run `./check.sh guide` from the workspace root.** Try [three exercises](Examples/Lessons/README.md). Restore an LED, lose confirmation of a save, then put a slow recorder beside a live display. No SDK or board needed.
3. **Follow [one application as it grows](Examples/Composition/GrowingAnApp.md).** See the exact change that adds HTTPS to an SCD40 sensor already serving HTTP, WebSocket and BLE. Then try [changing who controls an output](Examples/Composition/README.md#change-one-requirement).
4. **[Try the integrated room monitor](Examples/RoomMonitor/README.md).** Change a setting from two tabs, then follow a missed receipt through the database. Run the browser and C++ service locally or [replay fourteen hardware trials](Examples/RoomMonitor/Trial/README.md) with two C6s, an S3 and the Pi.

## What did six implementations teach us?

[Six implementations and four blind reviews](Research/Delivery.md) followed a room monitor from a threshold edit to the next warning. All six counted fresh conversions. The harder parts were telling the user what survived and keeping a second reader current.

- **Changing a setting.** [Separate the last command from the applied setting](Cpp/Results.md#separate-the-command-from-the-setting), then [recover after a failed save](Idf/Drivers.md#when-a-save-fails).
- **Sharing a reading.** [Count conversions once](Cpp/Delivery.md#count-conversions-once). Check a [page after a reboot](Idf/Connections.md#when-can-a-viewer-say-live), a [BLE read split across replies](Idf/Connections.md#one-ble-read-several-fragments) and a [slow second viewer](Idf/Tasks.md#what-if-a-viewer-falls-behind).
- **Choosing an owner.** Compare [a function, class and queued service](Cpp/ValuesAndFunctions.md#two-sliders-one-backlight). Measure the [rule and the display changes separately](Idf/Performance.md#isolate-the-rule-from-the-display-change).
- **Taking it to hardware.** [Check which clock matters](Cpp/Work.md#choose-the-clock-that-answers-the-question), [which device woke](Idf/Drivers.md#what-actually-woke-up) and [who can act on a connection](Idf/Security.md).

## Find the decision you need

| C++ question | Read | Inspect or run |
| --- | --- | --- |
| What should be a value, function or class? | [Values and functions](Cpp/ValuesAndFunctions.md) | [Two recorders and a display](ESPStateLab/README.md) · [Object sizes](ESPStateLab/Findings.md) |
| When is one file enough? | [Files and dependencies](Cpp/Components.md) | [Two clients rebuilt](Research/Language.md#layout) · [Module importer](Research/Language.md#modules) |
| What should the caller get on a miss? | [Values, absence and failure](Cpp/Results.md) | [Startup vs borrowed handle](ESPStorageLab/README.md) · [C++17–26 comparison](Research/Language.md#firmware-measurements) |
| Can a reader skip this value? Who controls the output? | [State, events and commands](Cpp/Delivery.md) | [History overflow](Examples/Lessons/Delivery.cpp) · [Two writers](Examples/ConnectedLight/README.md) |
| What survives cancellation? Can this loop keep up? | [Work, lifetime and cost](Cpp/Work.md) | [Explicit retry vs coroutine](ESPStateLab/Async/README.md) · [Audio stalls](Examples/AudioBuffer/README.md) |

| ESP-IDF question | Read | Inspect or run |
| --- | --- | --- |
| Which language features, headers and SDK dependencies work here? | [Build and components](ESP_IDF.md) | [Native API comparison](Research/Language.md#native-sdk) · [Probe](Research/Native/probe.cpp) |
| Can the next request recover after a driver error? | [Storage and drivers](Idf/Drivers.md) | [Simulated I²C](Examples/AirStation/DriverTest/README.md) · [Real failed STOP](Examples/Control/Wifi/Recovery/Nack.md) |
| Can I queue this buffer or release this callback? | [Tasks and callbacks](Idf/Tasks.md) | [Camera and microphone](Examples/SenseStream/results/README.md) |
| What happens after a missing reply or a reconnect? | [Connections](Idf/Connections.md) | [WebSocket client](Examples/SocketClient/README.md) · [BLE subscriber](Examples/AirBle/README.md) · [Test matrix](Examples/Connections.md) |
| What should survive a reboot before the upload finishes? | [Offline storage](Idf/OfflineStorage.md) | [Compare three stores](Examples/OfflineStorage/Comparison/README.md) · [Follow a receipt across boots](Examples/OfflineStorage/Delivery/README.md) |
| Can I upload without stalling the next sample? | [HTTP client reuse](Idf/Connections.md#reusing-an-http-client) | [HTTPS alone](Examples/HttpsSample/README.md) · [Separate worker](Examples/Control/Wifi/Upload/README.md) |
| Who may give commands or confirm delivery? | [Identity and permission](Idf/Security.md) | [Two controllers](Examples/ConnectedLight/Grants/README.md) · [Authenticated receipts](Examples/LoRa/Receipt/README.md) |
| What does this cost on a microcontroller? | [Performance and evidence](Idf/Performance.md) | [Compiler and linker](Research/Performance.md#settings-at-startup) · [Timed S3 runs](Research/Performance.md#timed-on-s3) |

## What counts as a rule?

| Kind | Example | How to decide |
| --- | --- | --- |
| C++ semantics | `value_or` evaluates the fallback expression even on a hit. | Check the language or library contract. Compile the intended call. |
| SDK contract | The registered handler argument must stay alive. | Check the API for the selected release. |
| Measured cost | A two-slot recorder occupied 16 bytes in our builds. | Repeat on the relevant target and configuration. |
| House preference | Start a small self-contained feature in one file. | Compare a real caller and an edit to its implementation. |
| Experiment | The module importer still needed `<vector>` in our probe. | Retry the control and the consumer on a new compiler. |

## Defaults after review

Use the [latest stable ESP-IDF](https://github.com/espressif/esp-idf/releases/latest), its paired tools and compatible stable components. Move to a preview for a specific missing capability. The [current builds](ESP_IDF.md#the-current-build) use 6.1.1 and GCC 15.2.0 in GNU C++26 and GNU C23 modes. Check what the actual library supports.

Try a modern feature on a caller you care about. Keep it when it makes the contract clearer or removes work and fits the budget. Compare the same failure paths and delivery guarantees. The [research index](Research/README.md) records where an example or measurement changed our minds.

## Use and update the guide

In another project, point its instructions to [the agent guide](AGENTS.md) in a local checkout of this workspace. Keep paths to examples and evidence available. Firmware has no handbook dependency.

[Change a recommendation](Examples/README.md#how-an-example-changes-the-guide) when a real caller exposes a problem. Add a reproducer, link the relevant result and say what still needs testing.

For exact source excerpts, place `<!-- excerpt: Examples/Lessons/LocalFailure.cpp -->` immediately above the opening fence, using the path relative to the page. `./check.sh guide` verifies the marked lines against their source and checks local links and headings. Use the [workspace checks](README.md#run-the-checks) for the behavior itself. Keep old measurements tied to their SDK and rerun affected comparisons after upgrades.
