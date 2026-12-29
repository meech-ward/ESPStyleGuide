# Files and dependencies

[Base guide](../STYLE_GUIDE.md) · [Module experiment](../Research/Language.md#modules)

## Start with one file

Put a small self-contained type and its implementation together. A type used only by one source file can stay in its unnamed namespace. A small reusable type can live in one `.hpp`. A feature can have several files without a matching header for every class.

```cpp
#include <recording/recorder.hpp>

recording::Recorder<2> log;
log.offer({60});
const auto next = log.poll();
```

The [entire recorder](../ESPStateLab/components/recording/include/recording/recorder.hpp) is one header. A caller needs its template definition. It has no ESP-IDF imports. Include what the header uses and test a translation unit that includes it first. For a free function defined in a shared header, use a form that permits definitions in more than one translation unit, such as an `inline` function. Avoid file-local mutable state in headers that would silently give every client a separate copy.

## When to split

Look at what a client must include, what it must know and which edits force unrelated clients to rebuild.

| Situation | Starting point | Reason to change |
| --- | --- | --- |
| Private feature logic | One `.cpp` with local helpers | A second caller needs the same decision |
| Small reusable value or template | One `.hpp` with definitions | Clients start inheriting expensive dependencies |
| SDK adapter or sizeable implementation | Short public header and a `.cpp` | A separate file hides no detail and adds repeated edits |
| Named C++ module | A contained experiment with a positive control | Exported types, editor or toolchain behavior fail on a supported target |

The [brightness implementation](../ESPStorageLab/components/brightness/lookup.cpp) keeps namespace and key names, read policy and type checks in one place. The [startup header](../ESPStorageLab/components/brightness/include/brightness/load.hpp) exposes a level and an SDK error. The [borrowed lookup](../ESPStorageLab/components/brightness/include/brightness/lookup.hpp) also exposes the handle, so the component still declares its NVS dependency publicly.

Split when the source file hides a dependency, keeps policy together or isolates edits. In the [two-client comparison](../Research/Language.md#layout), both layouts worked. Editing the header recompiled both clients. Editing the separate source recompiled only the implementation. This measures rebuild work. Check the linked image separately if flash space matters.

### Can a second project build it?

[Move a real C6 app into an empty directory](../Examples/Composition/GrowingAnApp.md#rebuild-from-just-the-inputs). Leaving out a shared header stopped the compiler. Leaving out a target defaults file still produced an image with a different flash configuration. Include both C++ dependencies and board configuration in the comparison. For SDK components, check [public and private requirements](../ESP_IDF.md#design-a-component-for-its-client) from the smallest consumer.

## Pass the smallest useful dependency

- If a decision needs a reading, pass the reading. A calculation should not need a sensor.
- If a feature must sample later, pass the operation or a concrete sensor with a clear lifetime. Distinguish a one-call borrow from a callback retained by another task.
- If clients need interchangeable devices, write down the common success, timeout and cleanup behavior. A template, function pointer or virtual interface can each be useful. Choose after deciding whether the device varies at compile time or at runtime.
- Assemble the feature where its resources are created. A display that only needs brightness should receive the resolved brightness. Passing it an NVS handle also gives it responsibility for storage decisions.

A second caller is evidence for reuse. A single caller can already justify a component when the separation protects hardware ownership or keeps a dependency off the host.

### Would this test catch the firmware breaking?

Put a fake at the boundary that supplies the hardware outcome. Keep the production caller, translation to a protocol result and state update in the test. In a scratch copy, make a failed save report success at the BLE boundary. Require the caller test to fail even if the monitor's internal state is still correct. [Two suites missed that change](../Research/Delivery.md).

[See the result in two actual service builds](../Research/Storage.md#first-reply). The changed wrapper still produced the expected storage calls and status bytes. Only the immediate write reply was wrong. A test that drove the characteristic callback caught it.

For timing, use the [deadline check shared by the host and the device](../Examples/TimerWake/Deadline/README.md) and then observe real wake times. A shared decision makes the test relevant. The device run checks its assumptions about time.

## Keep native alternatives in the comparison

An ESP-IDF component is a build and dependency boundary. A C++ named module changes how declarations reach the compiler. Either can exist without the other.

For shared firmware, use conventional includes for the standard library and SDK. When evaluating modules, compile a separate importer that actually constructs the exposed type and exercises its operations. On both targets with GCC 15.2 in GNU C++26 mode, the [module probe](../Research/Language.md#modules) passed with the vector used internally. The exported alias compiled, but a caller using `push_back` and `front` through it needed its own `#include <vector>` before the import.

A passing probe on a newer compiler deserves a second check with a real IDF client, an incremental rebuild and the intended editor. Keep the application free to choose the file layout that works there.
