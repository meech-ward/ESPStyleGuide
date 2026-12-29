# Performance and evidence

[ESP-IDF guide](../ESP_IDF.md) · [Portable design choices](../STYLE_GUIDE.md#budget-the-busy-path) · [Run the checks](../README.md#run-the-checks)

How often does the operation run, how much memory stays occupied, and what else must keep running when it stalls? Answer these for the caller you intend to ship.

[Compare like operations](#measure-the-workload) · [Budget a worker](#what-does-one-more-consumer-cost) · [Test a claim](#evidence-before-adoption)

## Measure the workload

Hold the caller, semantics, failure handling, SDK configuration and optimization flags constant except for the choice under test. Confirm that the linker retained the operation. Separate initialization from repeated work.

| Question | Comparison on ESP-IDF 6.1.1 | Limit |
| --- | --- | --- |
| What does returning a named C++ result cost? | In the [settings build](../Research/Performance.md#settings-at-startup) the app grew 80 B on C6 and 48 B on S3 relative to the C reader. | Includes the helper and conversion back to the caller's status and output interface. |
| Is opening storage part of each read? | On the [S3 Plus](../Research/Performance.md#timed-on-s3) the size build took about 137 µs per saved-byte load and 112 µs with the handle already open. | Warm reads. Check first use separately. |
| Does a class increase queue storage? | The [128-slot recorder and plain ring](../Research/Performance.md#settings-at-startup) each occupied 268 B on C6 and S3. Adding metadata to every queued reading changed the payload cost fourfold. | Object size leaves out caller stack, synchronization and delivery costs. |
| Should I optimize the whole application for speed? | Compare the final flags. In the [S3 Plus comparison](../Research/Performance.md#timed-on-s3), [two files at `-O2`](../Cpp/Work.md#optimize-one-loop-at-a-time) added 928 B and the whole app at `-O2` added 15,904 B over the `-Os` profile. | Medians of batch averages for these images. Try [your operation rate](../Research/Board/costs.html). |

For [timing](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/performance/speed.html), time a batch of short operations, account for measurement overhead and log outside the measured interval. For a deadline, capture individual delays, missed samples and worst observed stalls under realistic contention. [Separate device timing from round trips](Connections.md#measure-delay-at-the-owner-and-at-the-caller). A small binary cannot establish a timing guarantee.

## Can one initializer add 4 KiB to flash?

Look at the containing object. On the [8 MB Sense file test](../Examples/SenseCard/File/README.md#why-set-the-sentinel-at-the-start-of-the-trial), a static timing record held two arrays and a duration. Giving the duration a default of `-1` placed all 4,128 bytes in initialized data. Zero-initializing the record and setting `-1` when the trial starts moved it to `.bss`. The firmware image shrank by **4,112 bytes**. Static DRAM usage stayed the same.

Use a valid initial state for every reader. This change works because a single owner sets the duration before any attempt can fail or report. If readers need the sentinel at startup, consider keeping the status separate from the large buffer. Check the symbols and the final binary for the target profile.

## Isolate the rule from the display change

A [two-reading warning](../Research/Performance.md#warning-cost) changed a C6 monitor. Which cost belongs to the decision itself? Keep the old outputs, substitute only the rule, then restore the full change. Compare each with the same baseline.

| Same C6, GCC 15.2, `-Os` | Application change |
| --- | ---: |
| Count consecutive highs | +96 B |
| Also number conversions internally | +112 B |
| Send progress and sequence to viewers as well | +432 B |

Static DIRAM stayed the same. Two send functions on **separate paths** each grew by 64 B in the compiler’s frame estimates. Adding them would overstate the change on either path. Check the task under load before changing its stack. Try a full-width counter, a long uptime, an exact fit and a buffer one byte too short in the [actual encoders](../Research/Warning/format.cpp).

## What does one more consumer cost?

The [C6 uploader](../Examples/Control/Wifi/Upload/README.md#mcu-cost) adds a worker and HTTPS to a sensor that already serves WebSocket, HTTP and BLE. Counting the two waiting items alone would budget just 24 bytes. Here is the rest of the comparison.

| Where to look | Measurement | What it covers |
| --- | --- | --- |
| Application image | +107,920 B | Cancellation build against the combined publisher. The app partition had 107,424 B left. |
| [Linker map](../Examples/Control/Wifi/Upload/results/size.csv) | +1,476 B DIRAM | Includes data and code. |
| [Startup](../Examples/Control/Wifi/Upload/main/upload.cpp) | 8,192 B stack requested, two 12 B waiting items | Also account for task and queue overhead. The worker can hold one more job during a transfer. |
| [Recorder stalled and resumed](../Examples/Control/Wifi/Upload/README.md#stop-acknowledging-the-recorder) | Minimum free internal heap 183,984 B. Worker stack margin 4,196 B. | Observations on this run, with the recorder paused through eight offers. |

Keep image bytes, static data, bytes per queued item and per-function stack estimates separate. A compiler's frame estimate omits callees. Measure [stack headroom and heap use](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/performance/ram-usage.html) under load on hardware. Exercise first use, full queues, retry and shutdown.

## Check the instrument too

A [PowerBread reader](../Examples/Power/README.md#what-if-the-recorder-closes-without-stop) closed halfway through a sample. Clearing USB input still left 48–256 bytes before the next configuration in 30 of 40 final mid-sample trials. Discard the partial recording, require a fresh handshake and check the timestamps. With one bounded retry the reader recovered on all 80 reopens across two interruption points. The meter stayed powered and unloaded. This measures recovery of the recorder. Current accuracy under load and energy use remain open.

## Evidence before adoption

1. **Behavior.** Run portable tests with deterministic inputs, including equal readings, failed requests and an empty result. Verify what the caller retains after failure.
2. **SDK semantics.** Where supported, run against the [host target](../Research/Performance.md#settings-at-startup). A fake can inject rare failures. The SDK test checks whether the fake represents the actual API.
3. **Integration.** Build an independent ESP-IDF client against the real headers. Check the [effective flags](../ESP_IDF.md#the-current-build) and look for the operation in the linked image. Record SDK, compiler, dependencies, target and build options.
4. **Device behavior.** Run the relevant board and peripheral under realistic load. Capture firmware identity, input sequence and observed results. Look for missed events, unexpected restarts and resource use during retry and shutdown.
5. **Repeatability.** Give every new device log a build identity. Replay each cited capture, including failed trials. Try a missing row, a reset halfway through and a contradictory result. Check measurements against their own build before using them to justify a change.
6. **Upgrades.** Read the [release notes](https://release-notes.espressif.com/) and applicable [migration guide](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/migration-guides/index.html). Repeat the checks for affected callers and update the evidence.

For the [S3 fixture](../Research/Performance.md#timed-on-s3), `./check.sh board` builds the size profile and `./check.sh replay` analyzes existing recordings. Neither command flashes a device. Consult the fixture instructions for the other profiles and physical setup.
