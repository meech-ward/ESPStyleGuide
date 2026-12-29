# Who may hold the sign?

A technician controls the sign through a WebSocket. A BLE viewer connects to read the current brightness. The sign should stay lit. A second technician may take over when the current command expires.

Run this on the host. The [test](test.cpp) supplies verified identities as inputs. It never pairs a BLE device, opens a socket or operates an LED. The [original firmware](../README.md) retains its bench behavior.

```sh
./Examples/ConnectedLight/Grants/check.sh
SANITIZE=1 ./Examples/ConnectedLight/Grants/check.sh
```

## Keep three decisions separate

1. **Identity.** A trusted transport adapter identifies a device and supplies its local ID to [Panel::open](grants.hpp). Without a verified identity, the call fails. The ID in this exercise stands in for that adapter's result. Never let a request select the caller's identity or session.
2. **Permission.** One owner keeps up to three grants and one live link per transport. A viewer can read. A controller can also request a change. Both operations resolve the live link and its current grant. An occupied slot refuses a new connection until the previous link has closed.
3. **Control.** Only an accepted write claims the [desk sign](../main/sign.hpp). The existing sign decides whether the sequence, brightness, age and current owner allow the change. A timer calls `tick` between writes. Reading the sign observes the last applied level and leaves the deadline alone.

The distinction changes how a caller handles failure. Retrying an unchanged command after `control::Rejection::busy` can make sense while the request is fresh. A viewer who receives `Denied::read_only` needs a different grant. [The write result](grants.hpp) carries either reason in a `std::variant` so callers can keep the original command errors without duplicating them.

## Follow one takeover

| Local time | Event | Result |
| --- | --- | --- |
| 10 ms | First command received | The 500 ms lifetime starts. |
| 20 ms | Owner processes the command | Level 70, deadline still 510 ms. |
| 30 ms | Viewer tries to turn the sign off | Read-only refusal, still 70. |
| 509 ms | A second controller asks for 60 | Busy. Sequence 1 remains available. |
| 510 ms | The owner rechecks that request | First claim expires. The second controller gets 60. |
| 511 ms | A callback from the former viewer arrives | Stale. The new command stays in effect. |
| 1,009 ms | Timer checks the second command | Off, 500 ms from receipt at 509 ms. |

Run the same sequence with the transports reversed. The [replacement case](test.cpp) revokes a device connected on both links. It clears that device's active output, retires both sessions and refuses a reconnect. Re-enrolling as a viewer allows a fresh read. A delayed release or write from the old session cannot touch the new controller's command.

## What remains outside this exercise

Serialize calls through one owner. The example assumes callback tokens stay local, the clock advances monotonically and no token survives the panel's lifetime. Revoke and re-enroll to change a role. The generation counter refuses new opens on exhaustion.

For hardware, the adapter still needs verified enrollment, identity resolution on reconnect, checks before each private notification and teardown of revoked links and credentials. The policy only retires local state. Start with [the radio design decisions](../../../Research/README.md#dedicated-security-review) before applying this to private readings or a real output.

## Measure object sizes

Use the [state lab](../../../ESPStateLab/README.md) for each target's compiler flags. The script also syntax-checks the test with both cross-compilers. The [object symbols](footprint.cpp) measure C++ layout including padding. They exclude firmware code size, stack use and any transport or credential storage.

```sh
# Activate your ESP-IDF environment first.
./ESPStateLab/build.sh esp32c6
./ESPStateLab/build.sh esp32s3
./Examples/ConnectedLight/Grants/footprint.sh
```

[Measured with ESP-IDF 6.1.1 and Espressif GCC 15.2.0](sizes.txt) on 21 December 2026 UTC, GNU C++26, `-Os`, exceptions and RTTI disabled.

| Target | DeskSign alone | Panel including DeskSign | Result of write |
| --- | ---: | ---: | ---: |
| ESP32-C6 | 64 B | 120 B | 12 B |
| ESP32-S3 | 64 B | 120 B | 12 B |

The three grants, two live link slots and generation counter add **56 bytes per panel** in these builds. The result is a separate object. The compiler may keep it in registers or eliminate it at a particular call.
