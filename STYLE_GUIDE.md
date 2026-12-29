# C++ for ESP projects

**Ten-minute guide** · [Handbook](Handbook.md) · [ESP-IDF](ESP_IDF.md) · [Worked examples](Examples/README.md)

Start with the code you want to write at the call site. Make the ordinary path easy to read and the expensive or fallible parts easy to spot. Give each piece of mutable state one owner. These are our defaults for new work. Respect the contracts of the project you're changing.

## Write the caller first

An LED starts at 25. Restore its saved brightness. A missing setting means 64, a saved zero means off and a failed read must leave the LED alone.

<!-- excerpt: Examples/Lessons/LocalFailure.cpp -->
```cpp
[[nodiscard]] Status restore_with_expected(const FakeNvs& nvs, Led& led) {
    const auto saved = lookup_brightness(nvs);
    if (!saved) {
        return saved.error();
    }
    led.brightness = saved->value_or(default_brightness);
    return Status::ok;
}
```

Here `saved` is an `std::expected<std::optional<Brightness>, Status>`. The guard handles a failed lookup. On success, `value_or` handles a missing key and preserves a saved zero. [Compare the direct status version](Examples/Lessons/LocalFailure.cpp) and [the real storage client](ESPStorageLab/Examples/Settings/main/main.cpp). Run the three [host lessons](Examples/Lessons/README.md) from the workspace root with `./check.sh guide`.

Before designing a class, write that ordinary call, a failure and the next client that shares the resource. Name the work precisely. `latest()` reads a snapshot. `read_once()` starts a fresh measurement and may wait. `request_connect()` needs a way to report what happened after the request was accepted.

## Model the facts

Start with a value and a function. Use `const auto` when the expression tells you what the value is. Spell out types that communicate a unit, capacity or conversion. Prefer `Reading{.millivolts = 60}` and `std::chrono::milliseconds{50}` over unexplained numbers. Validate ranges before narrowing.

Derive a label from the reading. Storing `has_reading` alongside an optional creates a second answer to the same question. A last good reading and a later fault **can** both be true. Store both when the caller uses both.

Put an operation on a type when it protects an invariant. A single writer can check a revision in a function. If several handlers can bypass that check, give them [one owner with a checked setter](Cpp/ValuesAndFunctions.md#two-sliders-one-backlight). Keep independent transformations as functions. Use `std::span` or `std::string_view` for borrowed input. If work will outlive the storage, copy what it needs or transfer ownership.

Use `UpperCamelCase` for types, `snake_case` for functions and locals, and a trailing `_` for private data. Indent four spaces and brace guards. [Values and functions](Cpp/ValuesAndFunctions.md) covers storage, names and where a function belongs.

## Handle failure at the decision

| What can the caller learn? | Start with |
| --- | --- |
| A value is always available | `T` |
| Absence is ordinary | `std::optional<T>` |
| A value or a reason it failed | `std::expected<T, E>` |
| A command succeeded or has a domain error | `std::expected<void, E>` |
| The SDK status already answers the question | The native status |
| A lookup can fail **and** the caller decides what a miss means | `std::expected<std::optional<T>, E>` |

Use `[[nodiscard]]` when ignoring a result would hide a mistake. Check before `*` or `->`. Return `std::unexpected(error)` to propagate failure from an `expected` function. A bare integer can quietly become a successful value. With exceptions disabled, keep the error path explicit.

### Put the default where it belongs

`saved.value_or(std::nullopt).value_or(default_brightness)` would turn a failed read into a successful reset to 64. The opening guard preserves the error. When every caller wants the same defaulting policy, put it in one operation and return the chosen value with its source if diagnostics need it.

### Say what survived

A monitor applies a 400 ppm limit. The store loses confirmation while saving 900. The next request, 399, is invalid. What should the page show? **Using 400. Last request rejected. Saved value uncertain.** A rejection cannot settle the earlier write. [Try both possible restarts](Examples/Lessons/README.md#what-survives-a-failed-save) and see [what the C6 restored](Idf/Drivers.md#when-a-save-fails).

### Choose a guard or a chain

Branch where you mutate, retry, log or stop. In a pure calculation, try `number_in(field).and_then(check_percent).transform(scale)`. The range check can fail. Scaling a valid percentage always succeeds. [See the parser, conversion traps and measured flash costs](Cpp/Results.md).

## State, events and commands

Ask what a late or slow reader needs.

- **State** answers “what is true now?” A display can skip redraws. Keep the original acquisition time and show an outstanding fault until a good reading replaces it.
- **Events** answer “what happened?” Two readings of 600 ppm are two observations. Give each a sequence before the first lossy handoff. [Count fresh conversions](Cpp/Delivery.md#count-conversions-once) once, even when several readers see them. Bound the queue and tell the recorder about gaps.
- **Commands** answer “what did you do?” Say whether success means accepted, applied or saved. Decide what a retry means when the reply disappears.

[Run the slow recorder example](Examples/Lessons/README.md#one-sensor-two-readers). The screen sees reading 3, the queue holds 1 and 2, and a fourth request fails. The missing event and the failed request need different accounting. [Delivery and deadlines](Cpp/Delivery.md) covers several readers and competing writers.

## Give work an owner and an end

Start with one owner applying changes in order. Add a worker when a specific wait would prevent something else from progressing. State who can block and who owns each buffer through the last callback. Use RAII for a definite release. If shutdown can fail, let the caller observe and recover from it.

Trace a failed operation, a retry and a late callback from the first attempt. Cancellation starts cleanup. A replacement connection needs a way to reject stale work. [Wait for a current snapshot](Idf/Connections.md#when-can-a-viewer-say-live) before labeling a view live. For a time-limited output, [check the caller’s permission](Idf/Security.md) and enforce expiry locally even when the network goes silent. [Work and lifetime](Cpp/Work.md) · [ESP-IDF tasks](Idf/Tasks.md) · [Reconnects](Idf/Connections.md)

## Budget the busy path

Separate startup from repeated work. State the rate, longest tolerable pause and overflow policy. Count copies, padding, task stacks and buffers for each reader. A worker that resumes at the input rate keeps its backlog.

Try modern C++ where it simplifies the caller. Compare the same success, failure and recovery cases against the simplest native alternative. Measure linked size, memory and timing on the target when they matter. [Cost examples](Cpp/Work.md#budget-the-busy-path) · [How to measure](Idf/Performance.md)

## Grow one feature at a time

Start with a single `.cpp` for a local feature or a self-contained `.hpp` for a small shared type. Split when you can name the dependency or implementation detail it hides. Prefer ordinary includes. [Files and dependencies](Cpp/Components.md) explains the module experiment.

Use the [current stable SDK and its language defaults](ESP_IDF.md#the-current-build). Try the actual library operation on the target. Keep one startup path for a shared service. Follow [one sensor from a single caller to independent consumers](Examples/Composition/GrowingAnApp.md), including how to take an upload worker back out.

## Review the change

- Can the caller tell absence, zero and failure apart?
- Can a slow second reader join, fall behind and leave without changing the first?
- Who wakes blocked work, releases the resource and handles a failed release?
- What was measured on the board, and what was only built or simulated?
- Does a small consumer compile against just the public headers and dependencies?
- Change the actual caller in a scratch copy. [Does the test fail](Cpp/Components.md#would-this-test-catch-the-firmware-breaking) if a failed save reports success or the expiry boundary moves?
