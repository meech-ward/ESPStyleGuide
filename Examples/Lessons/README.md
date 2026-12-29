# Three host exercises

[Ten-minute guide](../../STYLE_GUIDE.md) · [Run the checks](#run-the-checks)

## Restoring LED brightness

[LocalFailure.cpp](LocalFailure.cpp) compares two callers of a simulated non-volatile storage (NVS) read. Start at `main`. Predict the status and final brightness for each row before reading the implementations.

| Read | Direct status or guarded `expected` | If the caller defaults on every error |
| --- | --- | --- |
| Saved 90 | Success, 90 | Success, 90 |
| Saved 0 | Success, off | Success, off |
| Missing key | Success, 64 | Success, 64 |
| Read failed | Error, still 25 | **Success, 64** |

`restore_with_status` checks the status before using the output parameter. `lookup_brightness` translates a miss to an empty optional so `restore_with_expected` can decide its own default. The [guide's shorter expression](../../STYLE_GUIDE.md#put-the-default-where-it-belongs) loses the distinction in the last row. Try substituting it for the guard and assignment in a scratch copy.

The fake treats a miss as absence. [See why the real NVS reader needs another check](../../Idf/Drivers.md#make-a-failed-read-distinguishable).

## What survives a failed save?

[Save.cpp](Save.cpp) models the [room monitor](../../Research/Storage.md#a-lost-confirmation). Start with a confirmed limit of 400 ppm. Change it to 900 and lose confirmation. The fake store can keep either value. Cover the last column and predict the other three.

| Request | Applied limit | Latest outcome | Persistence uncertain | What a restart could restore here |
| --- | ---: | --- | --- | --- |
| 900, write outcome unknown | 400 | Uncertain | Yes | 400 or 900 |
| 399, below the minimum | 400 | Rejected | Yes | 400 or 900 |
| 5,000, store fails before writing | 400 | Not saved | Yes | 400 or 900 |
| 400, confirmed | 400 | Saved | No | 400 |
| 0, confirmed | 0 | Saved | No | 0 |

Why write 400 again? An early return for an unchanged limit could leave 900 in storage. Try adding one at the start of `change`. Then try clearing the uncertainty flag on rejection. Each edit should break the lesson for a different reason.

The exercise assumes a successful initial restore and one synchronous writer. Its two restart outcomes are **simulated**. [See where the SDK needs recovery](../../Idf/Drivers.md#when-a-save-fails), then [pause a real monitor writer on the host](../../Research/Reconcile/check.cpp) while a conversion arrives.

## One sensor, two readers

[Delivery.cpp](Delivery.cpp) uses the C6 firmware's [History](../Control/Wifi/main/history.hpp) with a two-slot queue. It runs on a single thread with invented readings. Watch what happens when the recorder pauses.

| Step | Screen from `latest()` | Recorder from `front()` |
| --- | --- | --- |
| Two readings of 600 ppm | 2 at 600 | 1 then 2 pending |
| One reading of 640 ppm | 3 at 640 | Still 1 then 2. One drop. |
| Fourth request fails | 3 at 640 with fault | Acknowledging 3 fails. Drain 1 then 2. |
| New batch starts | Still 3 with fault | Empty |
| Fresh reading of 620 ppm | 4 at 620, fault cleared | 4 pending |

All three successful readings got an identity. The failed request got none. If you count only gaps in sequence numbers you can find the overflow and still miss the sensor outage.

Try returning `progress_.error` in place of `fault_` in `latest()` in a scratch copy. The new batch resets the attempt status too early for the screen. Compare the [recorded recovery](../Control/Wifi/Recovery/README.md) and [add a third reader](../Composition/GrowingAnApp.md).

## How we checked the exercises

On 15 December 2026 we tried five edits in separate scratch builds. All five compiled and each changed program exited with status 1. The unmodified exercises passed. These were host checks with assertions disabled.

| Single edit | What detected it |
| --- | --- |
| Default on any lookup error | The failed read changed the LED and returned success. |
| Report the new batch status as the sensor fault | Starting a retry made the fault disappear. |
| Skip the overflow count | Three offers and two pending items no longer reconciled. |
| Accept any positive acknowledgement | Acknowledging 3 incorrectly removed 1. |
| Suppress consecutive equal ppm values | Two distinct 600 ppm observations became one. |

On 21 December 2026, four separate edits to [Save.cpp](Save.cpp) also compiled and exited with status 1. We skipped the same-value write, forgot uncertainty on rejection, forgot it on a failure before writing and applied the new value before confirmation. All three unmodified exercises passed with and without sanitizers.

## Run the checks

From the workspace root, use a C++26 host compiler and standard library with `std::expected` support. Set `CXX` to select a compiler. These commands need no ESP-IDF installation or board.

```sh
./Examples/Lessons/check.sh
SANITIZE=1 ./Examples/Lessons/check.sh
```

Both builds enable optimization and disable assertions, exceptions and RTTI. Each failed check returns a nonzero exit status. The second command adds AddressSanitizer and UndefinedBehaviorSanitizer. Use `./check.sh guide` to include the offline link checks.

### Compile for the two chips

On 21 December 2026 all three exercises and the [web update retry](../../Research/Delivery.md#refused-work) also compiled to objects for ESP32-C6 and ESP32-S3. The [script](targets.sh) uses the [state lab](../../ESPStateLab/README.md) for its target flags. With ESP-IDF 6.1.1 and Espressif GCC 15.2.0 we used GNU C++26, `-Os`, exceptions and RTTI off. This checks compiler and library compatibility. It neither links the exercises into firmware nor measures their cost.

```sh
# Activate your ESP-IDF environment first.
./ESPStateLab/build.sh esp32c6
./ESPStateLab/build.sh esp32s3
./Examples/Lessons/targets.sh
```
