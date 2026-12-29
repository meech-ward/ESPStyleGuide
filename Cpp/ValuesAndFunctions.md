# Values and functions

[Base guide](../STYLE_GUIDE.md) · [Files and dependencies](Components.md)

## Read a local in one pass

Use `const auto` for a local whose meaning is clear from the expression. Spell out the type when its width, signedness, units or ownership matter. A copy can be exactly what a reader of shared state wants.

```cpp
const auto latest = meter.latest;            // A snapshot
const auto& calibration = settings.curve;    // A borrow
constexpr std::uint16_t supply_mv = 3300;
```

A `const` reference still depends on the lifetime and synchronization of the original. `std::span` and `std::string_view` are useful during a call. Copy into owned storage before keeping input beyond its owner's lifetime. A pointer plus a length copied into an event queue still borrows the bytes.

## Where a function belongs

| What changes | First spelling |
| --- | --- |
| A value transformation | `scale(raw, calibration)` |
| A fact about one value | `range.contains(sample)` |
| Mutating a bounded recording | `recorder.offer(reading)` |
| Related operations on byte sequences | `packet::encode(...)` and `packet::decode(...)` |
| Sharing a peripheral between requests | An owner that controls access and cleanup |

Prefer a small namespace for related functions. A class earns its constructor, identity and lifetime when it can prevent an invalid combination or protect a resource. Keep hardware reads visible in a verb even if the underlying driver makes a read look cheap.

### Two sliders, one backlight

A dial sets 30%. A web page still showing the old value asks for 90%. [Run the edit through three designs](../Research/Delivery.md#one-owner). Each checks the revision the web page saw. Moving the dial away and back still invalidates that page.

| Who can make an edit? | What I would write |
| --- | --- |
| One loop owns all writes | Keep the snapshot local and call `apply(state, edit)`. |
| Several handlers share the rule | Give `Backlight` a checked `set` and return a copy on read. |
| Every edit must wait its turn | Put the inbox inside the owner. Expose admission and a later result with the request ID. Check the revision when applying the edit. |

In the revised C6 comparison the direct function and class each used 8 B of static storage. With a two-slot inbox all three approaches used 48 B. Only the service placed the inbox and the value behind the same interface. All ran on one event loop. A real [handoff across tasks](../Idf/Tasks.md#handoff-between-contexts) has its own cost.

## Choose the work before the syntax

For a pure query, use the algorithm that asks the right question. `std::ranges::any_of` can stop at the first bad reading. Use a loop when each accepted item changes state or makes a call, so the order and first failure are easy to follow. Document whether a failed batch leaves earlier writes in place.

Validate lengths and ranges before indexing or narrowing. For instance, an eight-bit field may hold 255 while a percentage stops at 100. Name the unit first. Define how the feature handles out-of-range input before adding a cast or clamp. When hitting the numeric limit is the intended behavior, the [chip checks](../Research/Modern/check.cpp) exercise `std::saturate_cast` and `std::add_sat` on the bundled GCC 15.2 library. A percentage with a ceiling of 100 still needs its own rule.

## Make storage visible

Choose by lifetime and growth. A local `std::array` inside a task uses that task's storage budget. A vector that can grow during a callback has a different failure and latency profile. Decide when allocation is allowed and what happens when capacity runs out. Measure under the relevant load before promising a bound.

The [recorder measurement](../ESPStateLab/Findings.md) found 16 bytes for two slots and 20 for three on the tested targets. One reading is two bytes. Simply multiplying the number of samples by two would miss the bookkeeping and padding.

For simple integer formatting into a caller-owned buffer, start with `std::to_chars`. Check the error and use the returned end pointer. If a caller needs a C string, leave space for the terminator and write it on success. Before introducing a general formatter, check the [change in linked firmware size](../Research/Performance.md#settings-at-startup). A fixed output buffer bounds the output length alone.

## Names and layout

Use `UpperCamelCase` for types, `snake_case` for functions and locals, and a trailing underscore for private data members. Keep SDK spellings at their boundary. Pick a name a caller can use in a condition, such as `if (radio.can_retry())`. Comment on ownership, timing and surprising decisions. Avoid narrating what each line does.

Indent new C++ with four spaces. Put braces around guards, including single-line returns. Wrap a long call at argument boundaries and keep the failure case close to the operation. Follow the surrounding style in existing projects. Before adopting an automatic formatter, review its diff on a template, a designated initializer and a real error path.
