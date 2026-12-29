# Is it time to sample?

[Timer experiment](../README.md) · [Sleep and power](../../../Hardware/Power.md) · [C++ results](../../../Cpp/Results.md)

In [the first 100 ms request](../results/sense-run.txt) the S3 woke after 91,555 µs. A caller that samples immediately would be 8,445 µs early. Repeating the whole 100 ms wait would overshoot. Keep the original deadline and read the same monotonic clock after each wait.

## A deliberately narrow policy

Imagine a periodic sampler that can skip a slot. It may start from the due instant up to, but excluding, 2 ms later. The owner allows two sleep requests per slot and skips a remaining wait shorter than 1 ms. These are example choices. Set the window and minimum useful wait for your own task and hardware.

```cpp
const auto due = now() + 100ms;
if (const auto ready = sampling::wait_for_slot(due, now, sleep_for); !ready) {
    record_miss(ready.error());
    return;
}
sample();
```

[The decision](deadline.hpp) returns `std::expected<void, Miss>`. A failed sleep stops the attempt. A second early return ends the slot, even if the clock did not advance. A late wake misses the slot. The check only establishes the time at the last observation. A task that can be preempted before the actual read needs to check the acquisition timestamp too.

Keep `now()` and `due` in the same boot and clock domain. Here `now()` returns a steady time point with microsecond precision. The owner supplies a bounded `sleep_for(remaining)` that returns true on successful return and false on failure. On an ESP using explicit light sleep, check [timer arming and sleep entry](../main/main.cpp) against `ESP_OK` explicitly. A raw status converted to bool would treat successful zero as failure. Read the device's monotonic clock again on return. Use a separate [restart policy](../../../Hardware/Power.md#the-two-clocks) for deep sleep.

## Replay on the host

Run `./Examples/TimerWake/Deadline/check.sh` from the workspace root with Bash and a C++26 compiler. [The test](test.cpp) uses every light-sleep row in the ordinary [forward](../results/sense-run.txt) and [reverse](../results/sense-reverse.txt) runs and the IRAM [forward](../results/iram-run.txt) and [reverse](../results/iram-reverse.txt) runs. Each row starts an independent trial. Subtracting the measured elapsed time from the reported uptime reconstructs its starting instant.

- Six of twelve **measured** wakes fell inside the example window.
- Two left 8,445 and 8,444 µs. The host **simulates** one retry for exactly the remaining time in each case.
- Four left 64, 68, 296 or 288 µs. The policy skips those slots.

Those four archived timer trials measured first returns. Their simulated retries exercise policy only. The separate firmware below measures real retries.

## Run the same policy on the 8 MB S3

[The application](main/main.cpp) calls the exact [host-tested function](deadline.hpp). The adapter turns `esp_timer_get_time()` into a steady time point. It reports sleep success only if arming and entry succeeded and the returned cause bitmap contains just the timer. The first three slots request 100, 500 and 1,000 ms from independent starting times. The last requests 100 ms and deliberately delays the owner by two scheduler ticks after waking. There is no sensor attached to the timing path.

There are two commands per image. Each requires a fresh boot. Both use the same deadline and half-open 2 ms window. A second request is allowed only when at least 1 ms remains. `RUN` asks for the remaining time exactly. `MID` adds half the allowed window to the **second** request. This spends some tolerance on a later target and leaves less room for scheduler delays. A product that cannot tolerate a later target needs a different policy.

For the bench, [activate the SDK](../../../README.md#run-the-checks) and select the 8 MB S3 through the private [USB inventory](../../Bench/README.md). These commands run from the Deadline directory and replace that ESP's firmware. The radio can stay attached. This app uses no radio.

```sh
set -eu
./build.sh
shasum -a 256 -c images.sha256
bench() { python3 -B ../../Bench/bench.py --host "$USB_HOST" --profile sense --id "$BOARD_ID" "$@"; }
build=.build/sense/esp32s3
elf=$(shasum -a 256 "$build/wake_deadline.elf" | cut -d' ' -f1)
bench flash "$build"
private=$(mktemp -d)
for mode in RUN MID; do
    bench console --reset --seconds 4 --until '^SLOT idle$' >"$private/$mode.boot"
    grep -qx 'SLOT idle' "$private/$mode.boot"
    bench console --seconds 3 --send "$mode" --until '^SLOT armed$' | grep -x 'SLOT armed'
    sleep 4
    bench console --seconds 4 --send SHOW --until '^SLOT end ' >"$private/$mode.txt"
done
python3 -B replay.py "$private/RUN.txt" --elf "$elf"
python3 -B replay.py "$private/MID.txt" --elf "$elf" --mid
```

The `first_us` field excludes time already spent setting up the first request. Both deltas are measured from the same original due time. Negative means early. A zero retry length means no second call. If USB misses the output, repeat only `SHOW` before resetting. This compact report has no run ID. Keep each command, boot and reply together and count each boot once.

### What changed when the retry ran on hardware?

The 8 MB S3 ran ESP-IDF 6.1.1 with `-Os`, a 100 Hz scheduler tick and the ordinary sleep configuration. One 160,080-byte app ran both modes. Boot order was RUN, MID, MID, RUN, RUN, MID. The table shows the first slot on each boot.

| Retry target | First return relative to due | Second return relative to due | Result |
| --- | --- | --- | --- |
| Original due time | −8,350 / −8,351 / −8,346 µs | −71 / −63 / −65 µs | [1](results/edge-1.txt) · [2](results/edge-2.txt) · [3](results/edge-3.txt) all skipped as early |
| 1 ms inside the allowed 2 ms window | −8,349 / −8,348 / −8,351 µs | +936 / +937 / +941 µs | [1](results/mid-1.txt) · [2](results/mid-2.txt) · [3](results/mid-3.txt) all ready |

The simulation established how much time remained. It assumed the next wake would hit the requested instant. **Every real retry aimed at the exact due time woke early again.** Both later ordinary slots on every boot returned 38–46 µs after their due times and were accepted. All six delayed slots returned 15,440–15,449 µs late and were skipped. [The verifier](replay.py) recomputes retry eligibility, the next request and the decision against the original deadline.

The margin comes from this example's permitted latency. Avoid applying a 1 ms offset to arbitrary deadlines. If misses are unacceptable, measure the actual acquisition timestamp under representative load and choose a scheduling mechanism that meets that requirement.
