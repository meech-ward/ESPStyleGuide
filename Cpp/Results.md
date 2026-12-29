# Values, absence and failure

[Handbook](../Handbook.md) · [Ten-minute guide](../STYLE_GUIDE.md) · [Storage and drivers](../Idf/Drivers.md)

The [return type table](../STYLE_GUIDE.md#handle-failure-at-the-decision) starts with the reader. A caller that already holds a storage handle wants to distinguish a miss from failure. A caller restoring a device setting wants the resolved level. Compare [both real interfaces](../ESPStorageLab/README.md) and [two equivalent host callers](../Examples/Lessons/README.md#restoring-led-brightness).

## Keep the error meaningful

Forward the native status when the operation simply passes it through. If callers must distinguish a local condition from a driver failure, give that condition its own meaning in the result. Reusing a driver error for “reset required” leaves a caller guessing whether to retry.

Spell out `std::expected` by default. Use a local `Result<T>` alias when a family of functions repeats the same error type. Mark results `[[nodiscard]]` when ignoring them would hide a mistake. Check the result before `*` or `->`. Avoid `.value()` as a failure policy with exceptions disabled.

## Put the default where it belongs

An LED starts at 25. The application supplies a default of 64. A saved zero means off. A failed read must leave the LED alone. The [startup command](../ESPStorageLab/Examples/Settings/main/main.cpp) returns an SDK status.

<!-- excerpt: ../ESPStorageLab/Examples/Settings/main/main.cpp -->
```cpp
[[nodiscard]] esp_err_t restore_brightness(Led& led) {
    const auto level = brightness::load(default_brightness);
    if (!level) {
        return level.error();
    }
    led.brightness = level->value;
    return ESP_OK;
}
```

A [successful level](../ESPStorageLab/components/brightness/include/brightness/load.hpp) includes both `value` and `source`. Diagnostics can distinguish saved 64 from default 64 without reading again.

## Separate the command from the setting

A monitor has raised a warning at a limit of 400 ppm. A teacher requests 900. Storage reports an error after the write began. The teacher then enters 399, below the minimum. What should a second reader see?

| Question | Answer |
| --- | --- |
| Which limit controls the warning? | 400. Keep the warning and its reading count. |
| What happened to the latest request? | The monitor rejected 399 before writing. |
| Which value will survive a restart? | Unknown. The failed save may have written 900. |

The [monitor’s store](../Research/Storage.md#a-lost-confirmation) returns `std::expected<void, SaveError>` for one write. Its caller needs both the status and `may_have_written` to decide what to report. If [one owner](../Research/Settings/main/panel.hpp) makes that decision internally, it can return the native error and expose the resulting state separately.

**An error belongs to a request. Uncertainty can outlive it.** Keep that uncertainty visible on reconnect. Clear it after a confirmed save or a successful restore from freshly initialized storage. A rejection or a failure before the next write leaves the previous uncertainty unchanged.

In the [integrated monitor's emulator test](../Examples/RoomMonitor/NvsTest/README.md), a request to change 1,200 to 900 failed with the same flash error at two different points. One restart restored 1,200 and the other restored 900. Both requests invalidated the old edit revision. The next writer must read the current state before choosing what to save.

[Exercise the caller](../Examples/Lessons/README.md#what-survives-a-failed-save) · [See what NVS restored](../Idf/Drivers.md#when-a-save-fails)

## Avoid accidental success

Require both arguments when constructing `Level`. A bare integer error can silently construct a successful `expected<optional<uint8_t>, int>`. Directly constructing a result whose payload is an aggregate can also turn `0x1103` into brightness 3. The [conversion tests](../Research/Modern/conversions.cpp) check both mistakes.

In a C++ function returning `expected`, propagate a failure with `return std::unexpected(level.error());`. A command returning `expected<void, E>` succeeds with `return {};`. Compare the [two command callers](../Research/Language.md#command-comparison) before translating a status just for consistency. Keep the [borrowed lookup](../ESPStorageLab/components/brightness/include/brightness/lookup.hpp) for a caller that already has a handle and needs to decide what to do on a miss.

## Choose a guard or a chain

Use explicit branches where you update state, retry, log or stop. In a pure calculation, a short chain can read like the steps of the calculation. The [percentage parser](../Research/Modern/firmware/main/brightness.hpp) first parses an integer, then checks the range, then scales a valid percentage.

Here are both versions from the same source. The guards give a precise point to handle each failure. The chain names each step and leaves error propagation to the result type.

<!-- excerpt: ../Research/Modern/firmware/main/brightness.hpp -->
```cpp
[[nodiscard]] inline Result<Level> with_guard(std::string_view field) {
    const auto number = number_in(field);
    if (!number) {
        return std::unexpected(number.error());
    }
    if (*number > 100) {
        return std::unexpected(Error::out_of_range);
    }
    return scale(*number);
}

[[nodiscard]] inline Result<Level> with_chain(std::string_view field) {
    return number_in(field).and_then(check_percent).transform(scale);
}
```

Use `and_then` for another fallible step with the same error type. Use `transform` for a conversion that always succeeds. Use a branch or `or_else` for a fallback that should only run when needed. Arguments to `value_or` are evaluated even when the value exists.

## What did the cleaner call cost?

When an existing operation fills an output and returns a status, try converting it once at the point where the C++ caller wants a value. The [parser comparison](../Research/Language.md#firmware-measurements) added 16 bytes on S3 for that form. A second `expected` inside the parser raised the increase to 128 bytes with explicit guards. Prefer the clearest form at ordinary call rates. For a busy loop, [measure both forms with the intended optimization](../Research/Performance.md#timed-on-s3) before picking a winner.
