# Can a failed save survive restart?

[Research](README.md) · [NVS decisions](../Idf/Drivers.md) · [Recorder trials](Trials.md)

## A lost confirmation

A C6 monitor with an SCD40 applied a 400 ppm threshold. A test fixture committed 900 and deliberately reported failure. A request for 399 was then rejected. The device still used 400, the most recent request was invalid and the earlier save remained uncertain. Restart restored 900 over BLE, HTTP and WebSocket. The fixture simulated a lost confirmation after a successful commit. The flash chip experienced no forced power cut.

The [writer](Reconcile/settings.hpp) returns an error carrying the status and whether the operation might have written. Slow storage work happens outside the state lock. The [host test](Reconcile/check.cpp) pauses a writer and lets a new conversion arrive. Apply the result to the current state so that the conversion survives. A single owner can alternatively [record uncertainty internally](Settings/main/panel.hpp) and expose the applied level separately.

## First reply

Two service builds returned 0x81 to the BLE caller when the test injected a commit failure. A control changed just the immediate write reply to success. The subsequent state bytes and underlying storage calls stayed the same. Drive the real callback and check the response the caller receives as well as the state that survives it.

## Interrupted save

On the ESP-IDF 6.1.1 Linux partition emulator we started at brightness 25 and requested zero. We limited writes in four-byte words, opened fresh handles, then closed all handles and reinitialized the same partition.

| Budget | Setter result | Applied | Immediate lookup | After reinitialization |
| --- | --- | ---: | ---: | ---: |
| 8 words | Flash operation failed | 25 | 64 fallback | 25 |
| 9 words | Flash operation failed | 25 | 64 fallback | 0 |
| 10 words | Remove failed | 25 | 64 fallback | 0 |

With budgets 8 and 9, a byte read and a key lookup both reported absence. Neither predicted startup. Keep the current value and expose uncertainty pending a confirmed recovery. Run `./Research/Settings/check.sh` for the [panel’s simulated errors](Settings/check.cpp). The emulator measurements above are a separate experiment.

## Shared partition

In a second emulator test a different namespace held a marker of 42. Recovery remounted the shared partition and closed the other owner’s handle. Reopening still found the marker in all 15 trials. Coordinate every user before remounting, or dedicate a partition to the setting. A separate namespace alone cannot provide that isolation.

## NVS recovery

The [first sweep](Nvs/observed.txt) applies a limited write after one or two high readings. A [second sweep](Nvs/interrupted.txt) captures two interruptions. These tables are also inputs to the room monitor’s SDK checks. When a remount reported success but the subsequent open returned invalid state, the owner needed to schedule another remount for the next valid explicit request.

Of 231 pairs of interrupted operations followed by restart, 22 failed second requests survived. On the path where the user requested 1,200 again with unrestricted writes, all 231 third requests succeeded. These results characterize a file-backed emulator with a dedicated partition. They leave flash endurance, brownouts and actual device power loss open.
