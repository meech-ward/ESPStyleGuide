# Two writers on one monitor

Use [observe.py](observe.py) for read-only comparisons. [exercise.py](exercise.py) **persists threshold changes** on a dedicated bench monitor. It needs one fresh reading and a steady connection. Pause other editors and intentional outages during the run. The client holds two WebSockets and reuses one HTTP connection. The [firmware](../main/web.cpp) allows five open client sockets.

From the repository root, run the first command for a self-contained [preview test](test_exercise.py). The second runs against an existing [preview](../README.md#run-the-preview) or local port forward. Substitute its port. For direct access use the monitor's IPv4 address and omit the port.

```sh
uv run --script Examples/RoomMonitor/Host/test_exercise.py
uv run --script Examples/RoomMonitor/Host/exercise.py 127.0.0.1 --port 8080 --write
```

Both clients read the same revision. One disables warnings. The second must receive a conflict when it submits 5,000 ppm against the earlier revision. It reads again and sets 400 ppm. The client compares both sockets with `/api` and `/latest` as two more conversions arrive. Polls must leave the warning unchanged for the same reading under the same rule. Two consecutive fresh readings of at least 400 ppm should reach `active`. Lower readings exercise the reset.

Allow 10–20 seconds. The trial deadline is 45 seconds. Round-trip times include the network and any port forward. Compare them with `WEB edit` service times in [the USB capture](../README.md#capture-a-complete-boot). The preview's zero memory fields have no hardware meaning.

The [physical trial](../Trial/Bench.md) ran this client twice, including when the recorder queue was full. For user-interface behavior across a restart, run [the two-tab test](../Browser/README.md#keep-two-drafts-across-a-restart).

On success the original **numeric** limit is back in effect. An initial default becomes an explicit saved value. Revision and warning history can change. A missing confirmation or unexpected response ends the trial without an automatic retry or rollback. Check `/api` and compare the current boot, revision and limit with the starting line before making another edit.

## Use the BLE console as the other writer

[compete.py](compete.py) makes a single WebSocket edit on the isolated bench. Use three distinct thresholds for the starting value, the console edit and the WebSocket proposal. The examples below assume a starting limit of 1,000 ppm, an existing local port forward and a connected [Sense console](../Central/README.md). No automatic restoration or retry occurs.

1. Run the first command. At `READY`, issue `READ` on the Sense. Confirm the boot and revision match. Send `SET 800` on the Sense and confirm it succeeded. Type `800` and press Enter in the WebSocket terminal within 120 seconds. The client checks for one confirmed change to 800, submits the old draft and verifies a conflict and a final reading of 800.
2. Issue a new `READ` on the Sense. Run the second command to save 700 immediately. Without another `READ`, send `SET 900` on the Sense. Expect ATT 129. Read again to verify 700. To restore the original setting, use a fresh read followed by an explicit console save.

```sh
uv run --script Examples/RoomMonitor/Host/compete.py 127.0.0.1 --port 8080 --write --set 700
uv run --script Examples/RoomMonitor/Host/compete.py 127.0.0.1 --port 8080 --write --set 700 --fresh
```

The WebSocket reply identifies the applied value and revision. Use the console transcript to establish which client made the change. Run `uv run --script Examples/RoomMonitor/Host/test_compete.py` to check both directions on loopback. There the other writer calls the preview’s C++ service directly, so only the hardware run covers Bluetooth.
