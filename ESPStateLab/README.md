# One meter, two recorders

**Give each recorder its own limit.** A display can read the latest voltage. A recording must preserve two separate 60 mV readings even though they look identical on screen. If a recorder falls behind, the caller needs to know which recording is incomplete.

This is the meter experiment from the Swift architecture review (`SwiftReviews/01-architecture/Synthesis.md`), expressed in ordinary C++ with a single owner. The [ESP-IDF client](Examples/Meter/main/main.cpp) also runs unchanged on a host.

## What I want to write

```cpp
recording::Recorder<2> short_log;
recording::Recorder<3> full_log;
for (const auto reading : incoming) {
    short_log.offer(reading);
    full_log.offer(reading);
}
short_log.finish();
full_log.finish();
```

There is no subscription machinery. The code that receives a reading decides which recorders get it. Construction alone does nothing. A new recorder gets its first event when the owner calls `offer`. An existing reading stays available to the display.

| Moment | Display | Two slots | Three slots |
| --- | --- | --- | --- |
| The meter sees 58 | 58 | Hasn't joined | Hasn't joined |
| Both join, then 60 arrives twice | 60 | 60, 60 | 60, 60 |
| 61 arrives before anyone drains | 61 | Prefix retained, overflow latched | 60, 60, 61 |
| Owner finishes and drains | 61 | 60, 60, overflow | 60, 60, 61, finished |

The meter counts four inputs. A recording can report only what happened **from its first offer onward**. Any loss before that boundary needs a separate check at the source.

## The public contract

[Recorder](components/recording/include/recording/recorder.hpp) has fixed capacity and one owner. Pass it by reference when draining. Copying is disabled so a helper cannot drain a private copy and leave the original full. Its operations never wait. Calls on the same instance must be serialized by the owner.

- `offer` stores a reading if space remains. A full buffer alone is fine. The **next** offer while full closes this segment with overflow. The owner can keep serving other readers.
- `poll` returns the oldest accepted reading or a status. `waiting` means the open recorder is currently empty. After the prefix drains, `finished` or `overflow` repeats. Inspect that final status before committing a recording.
- `finish` rejects further offers. Calling it twice or after overflow preserves the original outcome. Start a fresh instance for another segment.

Use a plain value for the display. If the producer can wait, a blocking queue may be simpler. When the producer is an interrupt or another task, establish a [safe handoff](../ESP_IDF.md#handoff-between-contexts) first. A recorder is a poor substitute for an RTOS queue across execution contexts.

For an asynchronous example, compare [explicit retry state and a C++ coroutine](Async/README.md) with the same callback, cancellation and replacement cases.

## Try it

From this directory, run `./check.sh` with a host compiler in C++26 mode. The script checks the complete client output and compares each recording operation against a reference deque in debug and optimized builds. The header itself still requires only C++20.

Activate the [workspace SDK](../README.md#run-the-checks) first. From this directory, build Meter for both targets with the stable ESP-IDF toolchain. No device is required.

```sh
./build.sh esp32c6
./build.sh esp32s3
./footprint.sh
```

The footprint probe uses GNU C++26 and the architecture flags ESP-IDF generated for each target in `.build/<chip>/toolchain/cxxflags`. Rebuild both projects after changing the SDK or compiler. A missing or mismatched configuration stops the probe.

[S3 timings and queue loss](../Research/Performance.md#timed-on-s3) · [Findings and limits](Findings.md) · [Client output](Tests/Meter.txt) · [Target comparison with a plain ring](../Research/Performance.md#recorder) · [Delivery policy](../STYLE_GUIDE.md#state-events-and-commands)
