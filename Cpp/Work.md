# Work, lifetime and cost

[Handbook](../Handbook.md) · [Ten-minute guide](../STYLE_GUIDE.md) · [Tasks and callbacks](../Idf/Tasks.md) · [Measurement](../Idf/Performance.md)

State who calls the code, where the state lives and which operations may overlap. Start with one owner making changes in order. Add parallel work for a specific reason such as keeping a time-sensitive callback short. Treat each wait as a place where the state could change.

## Follow a retry through cancellation

For a short retry loop, start with explicit state and return the next action. Let the transport perform it. Test a stale completion after replacement and cancellation at each wait. In the [retry comparison](../ESPStateLab/Async/README.md) the explicit owner took eight bytes. The coroutine handle took four, plus a 60-byte frame request on each start with the tested allocator. A coroutine can make a longer sequence easier to follow. Account for its frame, allocation failure and the last possible callback before destroying it.

A cancellation request can arrive while a driver still holds a pointer. Keep the callback context alive through the final use. A second connection attempt must have a way to reject a late completion for the first one. Test the order directly by delivering the old callback after the new attempt starts. A delay in a test proves little about ordering.

## Choose the clock that answers the question

- **Is the reading fresh?** Age it from the last accepted observation. During a [GNSS parser pause](../Examples/Gnss/README.md#s3-plus-on-the-bench), another 2,920 bytes arrived while the fix expired. When service resumes, preserve acquisition times or [discard stale backlog](../Examples/Gnss/Backlog/README.md#three-boots-on-the-plus) before reporting a live position.
- **When is the work due?** Keep the original deadline across an early wake. Bound retries and handle a clock that makes no progress. The [S3 retry](../Examples/TimerWake/Deadline/README.md#what-changed-when-the-retry-ran-on-hardware) woke early a second time. The same policy hit the target exactly in simulation.
- **Can we play the audio?** Compare each arrival with its playback deadline. In a [HaLow TCP run](../Examples/HaLow/Media/README.md), no gap exceeded 134 ms, yet 493 of 500 blocks missed a 200 ms allowance. A stream can arrive regularly and run late throughout. Count missing and late blocks separately.

## Make cleanup observable

A long-running owner needs a way forward when cleanup fails. Preserve the resources still in use. Retry the remaining steps before the next use or expose a state the caller can act on. Test a good reading, failed cleanup and another request after recovery. The [sensor test](../Examples/Control/Wifi/SamplerTest/README.md) covers each step. On a [C6 with a real SCD40](../Examples/Control/Wifi/Recovery/Nack.md), a failed stop left the driver handle in use. Retrying that stop succeeded before the next acquisition.

Use RAII for resources with a definite release operation. If shutdown must wait or can fail, expose a completion point that the caller can check while it can still act. The [ESP-IDF companion](../Idf/Tasks.md#callbacks-and-lifetime) describes the lifetime of an ESP event handler.

## Budget the busy path

Separate startup work from repeated work. Load settings once and pass the result to the consumers. For a sampling loop, state the required rate, longest tolerable pause, memory budget and overflow behavior. Size buffers for that pause. Keep allocation, blocking I/O and diagnostic formatting out of a time-critical callback unless their cost is bounded and fits.

Check both the stall and the recovery. At 16 kHz mono, four 20 ms blocks of 16-bit audio hold 2,560 bytes before bookkeeping. In the [simulated audio sender](../Examples/AudioBuffer/README.md), pausing for 200 ms lost all 1,920 samples beyond that capacity. The delivered prefix had no gap. A separate final count exposed the loss. A sender that resumes at exactly the input rate will keep its backlog.

Count copies and bytes per item, including padding and each subscriber. Preallocate when growth would miss a deadline. Compare alternatives with the same failure and delivery guarantees. Use the [target measurements](../Research/Performance.md#settings-at-startup) for a starting point and [time the real workload](../Idf/Performance.md#measure-the-workload) before promising a rate.

### Optimize one loop at a time

If a few loops dominate, try speed optimization on their source files first. On the [S3 test application](../Research/Performance.md#timed-on-s3), optimizing the parser and recorder files alone cut the checked recording loop from 321 to 156 ns per sample for 928 additional bytes. Compare the size, stack headroom and timing of the resulting image. Keep the simpler configuration when it already meets the budget.
