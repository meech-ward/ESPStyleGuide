# One light, two controllers and a status page

A XIAO ESP32-C6 serves HTTP, opens an outbound WebSocket and advertises a BLE GATT service. The Pi issues WebSocket commands and reads status over HTTP. An S3 Sense can take over locally at any time after startup. Everything drives the **one active-low onboard LED on GPIO15**. A nonzero value turns it on. The percentage tests the protocol, with no PWM or mechanical load.

[Light](main/light.hpp) · [Desk sign](main/sign.hpp) · [Output and lock](main/device.cpp) · [New bench runs](Bench/README.md) · [Tasks, timer and HTTP](main/main.cpp) · [BLE adapter](main/ble.cpp) · [Host checks](check.cpp) · [Handoff](trial.py) · [Link failures](interrupt.py) · [How to combine examples](../Composition/README.md)

## Pick an application rule

Build the original light with `./check.sh light`. The table below applies to this profile and the instrumented `./check.sh light timing`. The [desk sign](Bench/README.md) uses `./check.sh light sign`, the same adapters and a different rule. Connections alone have no claim. Neither profile dims the LED.

To give viewers and controllers separate permissions, run the [offline grant exercise](Grants/README.md). It uses the same desk sign with simulated identity checks.

## Decisions to make in your own app

| Event | This application's policy |
| --- | --- |
| WebSocket connects with no BLE owner | Grant a new session, clear the old command and restart sequencing. |
| BLE connects | Transfer control immediately, including when the WebSocket is still healthy. An idle BLE connection can exclude remote control indefinitely. |
| Either link sends a command | Check the owner and session, then sequence, range and local age. Rejection leaves the previous deadline alone. |
| Command expires | Clear the command and output locally. Keep the connection. |
| Active controller leaves | Clear the output. Every socket displaced by BLE, including one opened during its hold, must reconnect **after** BLE leaves and send a fresh command. Late disconnects from other sessions have no effect. |
| HTTP request | Return one snapshot of state and GPIO readback. Polling cannot refresh or expire a command. |

The [shared rule](../Control/control.hpp) returns a command or a specific rejection. [Light](main/light.hpp) holds an optional accepted command. An explicit zero is current and off. Expiry leaves it absent and off. This is why the expiry counter also advances for a zero that times out. The 250 ms lifetime starts at local receipt of the first WebSocket fragment or entry to the BLE write callback. Network time before then is unknown. A 5 ms periodic timer checks the deadline between events. Its scheduling delay matters.

The two adapters call the same small operation. A short critical section serializes the owner transition, expiry check and GPIO edge. The HTTP handler copies the snapshot, then formats and sends outside the lock. The [outbound component](../SocketClient/components/outbound/include/outbound.hpp) owns each socket and all retries. NimBLE owns the GATT callbacks. Neither path retains a borrowed request buffer. The command target, arbitration policy and status endpoint live in this app.

The [output adapter](main/device.cpp) takes one decision time in milliseconds under the lock. If a lit command expired on entry it issues OFF before applying a fresh ON. These may be adjacent register writes. A timer tick can be late and a passive reader can still see a lapsed command until the owner runs. Use timestamps from the device for deadlines and independent instrumentation for electrical timing. Avoid doing blocking I/O under this lock.

The [BLE link](main/state.hpp) commits its candidate session only if the application accepts the new peer. A disconnect and host reset may both arrive. Release the peer once and wait for synchronization before advertising. A setup failure reports its own NPL or NimBLE status. Transient advertising and address selection failures schedule a retry on the host queue.

## Reproduce on an isolated bench

These protocols have no authentication or encryption. Keep them on the private test network. The boot tag selects a device. Anyone in range could claim BLE control. Use only the onboard LED.

1. From the workspace root run `./Examples/ConnectedLight/check.sh`, then `./check.sh light` and `./check.sh ble sense`. [Flash by identity](../Bench/README.md#know-which-board-will-change) with the full partitions for `Examples/ConnectedLight/.build/esp32c6` (4 MB C6) and `Examples/Control/Ble/.build/esp32s3-sense` (8 MB S3 Sense). The panel attached to our C6 was unused.
2. [Join the C6 over USB](../Bench/README.md#start-a-wi-fi-example). BLE starts before provisioning. `LIGHT local peer=<tag>` repeats before each USB prompt. Wait for the lease and `LIGHT ready peer=<tag>` before running the network trial.
3. On the Pi keep `ConnectedLight/{trial.py,interrupt.py}` and `SocketClient/peer.py` under one parent. From there run `python3 -Bu ConnectedLight/trial.py "$C6_IP" --bind "$PI_IP"`. Use the test network addresses. After READY send `SOURCE <Pi IPv4>` to the C6 over USB. Port 8123 carries the [outbound connection](../SocketClient/README.md). HTTP `GET /state` uses port 80.
4. When the Pi prints `HOLD <tag>`, send that line to the Sense within a few seconds. Wait for END PASS on the Sense and PASS on the Pi. Stop retries with `SOURCE 0.0.0.0` on the C6. Wait for the current attempt to end.
5. Repeat with `interrupt.py`. On HOLD start the same Sense command. At DROP WIFI NOW send `DROP` to the **C6**. Later at DROP BLE send `DROP <tag>` to the **Sense**. This last command intentionally reboots the Sense after a nonzero command. Wait for PASS, then clear the source as above. Use a single console owner per board. A USB reader may need to release the port for each send.

For the light, the WebSocket command is `SET <sequence> <percent>`. Start each connection at 1. Sequence must increase and values are signed from −100 to 100. The replies are APPLIED, STALE, ORDER, RANGE, EXPIRED or FORMAT. After STALE, poll `STATUS` for the active owner, session, current flag, percent and GPIO state. Close and reconnect once the local owner leaves. A fresh request on the displaced socket will stay stale. For BLE use the [five-byte encoding and status](../Control/Ble/README.md). Its compact diagnostic counters wrap at 256. The HTTP snapshot includes full counters, the active transport and its connection number.

## Earlier light recordings on 14 December 2026

These captures predate the two-phase startup, callback fixes and new output instrumentation. The original image waited for DHCP before starting BLE. For current builds and separate expiry counters see [the new measurements](Bench/README.md).

ESP-IDF 6.1.1, GCC 15.2.0 and GNU C++26 produced a **1,352,288-byte** C6 application after the [checkout path fix](../Composition/README.md#move-the-application-and-rebuild). The first three recordings used one boot of the earlier 1,352,352-byte image. The final recording used fresh boots of both boards. Each HOLD also tested two rejected out-of-order writes after sequence 256 and a final accepted zero. The times cover the 300 accepted nonzero BLE writes per trial.

| Pi transcript | Result | Median / maximum ATT round trip | C6 minimum internal free heap |
| --- | --- | ---: | ---: |
| [Initial handoff](results/first-peer.txt) | 83/83 remote requests refused during local control. The rejoin check observed idle. | 39.171 / 134.165 ms | 236,356 B |
| [With application reply](results/barrier-peer.txt) | 94/94 refused. The old session stayed displaced after release. A new session applied 70 then zero. | 34.221 / 89.215 ms | 235,988 B |
| [Wi-Fi drop and Sense reset](results/interrupt-peer.txt) | 300 writes survived the Wi-Fi interruption. After the remote S3 rebooted the output expired before disconnect. | 34.156 / 104.187 ms | 235,880 B |
| [Rebuilt in two directories](results/mapped-peer.txt) | 93/93 refused. A fresh WebSocket took over after release. All 300 BLE writes succeeded. | 39.173 / 84.214 ms | 237,736 B |

The final C6 ELF SHA-256 was `972b6614130f646b1b195a3f5b493f6a8c480fee836b7fd7d4eff0ea8c519468`. The Pi and [C6](results/mapped-c6.txt) reported stack margins of 4,424 bytes for HTTP and 4,768 bytes for the socket task. The [Sense](results/mapped-sense.txt) saw the same expiry count of three at the start and end of the hold. This last run repeated the handoff. The Wi-Fi drop and remote S3 reset were captured on the earlier image.

**Test ordering mattered.** Sending the upgrade response on the Pi did not establish when the C6 had processed it. The Pi now waits for the harmless invalid request READY to return FORMAT before observing ownership on a different socket. An ordinary application can use a status request for the same purpose. We kept [the failed observation](results/first-peer.txt) and changed only the peer. Both trials rejected a fragmented request delayed 320 ms, even with a successful ping between fragments.

**Output timing mattered too.** In the second handoff the controller recorded a 253 ms command expiry. Another three expiries occurred between the explicit zero and observing the BLE owner. A loop including HTTP, a command and a 220 ms sleep cannot guarantee uninterrupted output. During each BLE hold, no additional expiry appeared between the initial and final GATT reads.

In the interruption trial, HTTP showed BLE session 3 holding 60 before and after the Wi-Fi loss. A replacement WebSocket still received STALE. After release, a fresh session could write. The Sense then set 75 and restarted. The C6 recorded an expiry at **253 ms** with BLE session 4 still connected. The Pi observed off 205 ms after it first observed on. The two clocks measure different intervals. The HTTP and socket task stack margins in this recording were 4,424 and 4,704 bytes. None of these runs establishes a worst case or suitability for driving an actuator.

[Handoff replay](replay.py) and [interruption replay](replay_interrupt.py) reconcile the Pi, C6 and Sense transcripts in [results](results/). They pin the recorded images and test order independently of file digests. The old C6 transcripts keep application events, omit SDK diagnostics and redact the lease. The handoff peer recorded only every tenth poll. The historical replays cannot establish what happened in the omitted intervals. The Sense restart retains the reset reason. These are fixed recordings. Reruns have different tags, timings and counters.
