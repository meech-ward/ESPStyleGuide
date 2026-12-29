# Applying the ESP guide

Respect the project's instructions and public contracts. Read the [ten-minute guide](STYLE_GUIDE.md) once. Use the [handbook index](Handbook.md) to open the chapter for the change. Check the closest working caller before proposing an abstraction.

For a firmware project using this guide, the paths and commands below refer to the guide checkout. Use the project’s own build and test commands for its changes. Loading this guide gives no permission to access a device, change a network or flash firmware.

## Before editing

- Write the ordinary call and a failure. What does success mean, who owns the state and who ends the work? For shared data, add a second reader or writer with a different need.
- For a small change, keep the surrounding layout. Use [values and functions](Cpp/ValuesAndFunctions.md), [results](Cpp/Results.md) and [file boundaries](Cpp/Components.md) as needed. Begin with ordinary includes and the simplest C++ or SDK operation that meets the contract.
- For SDK work, use the [latest stable release](https://github.com/espressif/esp-idf/releases/latest), matched tools and compatible stable dependencies. In this repository, activate the installed SDK and run `./check.sh latest` when online. A preview needs a specific missing feature. Record it in `ESP_IDF_PREVIEW_FEATURE` and say when to return to stable.
- Keep the [SDK language defaults](ESP_IDF.md#the-current-build). On 6.1.1 these are GNU C++26 and GNU C23. Check effective flags and the actual operations you use. Choose a fresh build directory if a cache is stale. Exclude `work/` and generated builds from source searches.

## While working

Choose checks for the promises that changed.

| Change | What to exercise |
| --- | --- |
| Return type or setting | Keep success flat. Distinguish failure, absence and zero. Check the caller's state after each and [test the SDK's behavior](Idf/Drivers.md) where feasible. |
| Saved edit | [Separate applied value, latest reply and confidence in storage](Cpp/Results.md#separate-the-command-from-the-setting). Test a failure before writing, a lost confirmation, a rejection, another reader and a restart. |
| Component boundary | Compile a real consumer against its declared dependencies. Add a second translation unit for shared definitions. |
| Long-running owner | Identify waits, callback context, buffer lifetime and last possible use. Test failed cleanup, another request and a late completion. Exercise overflow and the final event if promised. [Tasks](Idf/Tasks.md) |
| Several services | [Trace one feature as it grows](Examples/Composition/GrowingAnApp.md). Keep one startup path per shared service. Decide what survives a disconnect. Confirm readiness on each connection with its own application response. |
| Reconnecting viewer | Restart the producer with a lower sequence. Deliver an old frame and timer. Check the [first current snapshot](Idf/Connections.md#when-can-a-viewer-say-live), then try silence and a failed queue submission. |
| Multiple readers | Fail a request, retry and watch another reader throughout. Count attempts without measurements separately. Stall each reader in turn. Compare IDs offered, admitted, stored and confirmed. [Worked comparison](Examples/Control/Wifi/Upload/README.md) |
| Multiple writers | [Separate the connection from its claim](Examples/Composition/README.md#change-one-requirement). Test zero, exact expiry, retry on the same connection and an old holder leaving after takeover. Exercise the decision used in firmware. |
| Private data or control | State the bench assumptions. [Separate verified identity, permission and command lifetime](Idf/Security.md). Check revocation, re-enrollment and pending work. Keep credentials out of examples and logs. |
| Sleep or buffering | Test a late or repeated wake against the original deadline. Check acquisition time, event identity and [pins still needed during sleep](Idf/Drivers.md#what-actually-woke-up). |
| Busy path | Set rate, pause, bytes per item and stack budget. Count transport, heap and copies too. Compare equivalent behavior on the relevant targets. Use the [S3 fixture](Research/Performance.md#timed-on-s3) only when its workload fits. |

## Before reporting

Run [the relevant checks](README.md#run-the-checks) and build the affected firmware profiles. Keep pure decisions testable on the host. For a changed promise, [introduce a mistake in the real call path](Cpp/Components.md#would-this-test-catch-the-firmware-breaking) in a scratch copy. Confirm the relevant test fails and the original passes. Distinguish compiled, linked, simulated, replayed and observed on hardware. Record exact SDK, compiler, target, dependencies, optimization and image identity with new measurements. Retain raw, shareable logs and replay cited captures, including failed runs. Separate estimates from timing and stack high-water marks. Keep historical results labeled when upgrading.

## Editing the guide

Separate portable guidance, SDK contracts, measured costs, compiler issues and house preferences. Add a small reproducer for surprising behavior. Put an open choice beside the example and link it from the index. Retest affected workarounds and costs on upgrades. Run `./check.sh guide` after editing the handbook.
