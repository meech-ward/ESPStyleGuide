# Combining features in one ESP application

[Example index](../README.md) · [Connection behavior](../Connections.md) · [C++ guide](../../STYLE_GUIDE.md) · [ESP-IDF guide](../../ESP_IDF.md)

Start with what the application does. A camera might expose a local status endpoint, receive live commands over a WebSocket client, accept nearby settings over BLE and upload a thumbnail over HTTPS. The same application decides which commands are current and how much memory capture may use. Each transport translates those decisions into messages.

[Grow an air monitor one change at a time](GrowingAnApp.md) for a worked example, from a single caller to an independent uploader. Use the table below to find the actual entry points when combining a different set of features.

[Run Room Monitor](../RoomMonitor/README.md#run-the-preview) to add a second settings writer and an independent recorder. Start with two tabs on the host. On the bench, change a draft in the browser during a BLE save. Follow the [single edit function](../RoomMonitor/main/service.hpp) to see why sampling can continue while a second writer gets a busy reply. The [combined host test](../RoomMonitor/Host/check.py) blocks the recorder until the queue overflows, then compares the stored readings with the panel feed.

## Pick the parts

| Job | Read this first | What the new application decides |
| --- | --- | --- |
| Serve current state over HTTP | [`latest` and `start_server`](../Control/Wifi/main/main.cpp) | Own one server and register routes. Copy a snapshot under its lock. Format and send after unlocking. |
| Fetch state over HTTP | [`fetch` and `receive`](../AirDisplay/main/main.cpp) | Give the outbound client a task with a timeout. This example expects a known length and a small text body. Choose the size, format and freshness policy for your own API. |
| Receive WebSocket commands as a server | [`connected` and `message`](../Control/Wifi/main/main.cpp) · [short writes](../Control/Wifi/main/transport.hpp) | Decide who may replace an active controller, when a message is complete and when it expires. |
| Accept BLE commands | [Single peripheral](../Control/Ble/main/peripheral.cpp) · [combined callback](../ConnectedLight/main/ble.cpp) | Read `access` and `gap`. Copy the write before returning. Commit a new peer only on acceptance. Decide what a read can distinguish and whether a connection alone takes control. |
| Publish BLE notifications | [C6 publisher](../Control/Wifi/main/ble_latest.cpp) | Register characteristics with one NimBLE host. The example may overwrite pending readings and lives until reset. Decide what loss and shutdown mean for your data. |
| Watch a BLE peripheral | [Sense subscriber](../AirBle/main/central.cpp) | After every connection, discover, subscribe and read. Decide whether the same selector should still work after a reboot. |
| Serve video and audio | [Capture tasks](../SenseStream/main/main.cpp) · [viewer](../SenseStream/main/viewer.cpp) | Bound the buffers, decide what to drop first and return borrowed frames on every exit. |
| Keep status available when a camera viewer stalls | [Preview under load](../Preview/README.md) · [viewer leases](../Preview/main/viewers.hpp) | Decide who can occupy a connection, how long one send may hold the server and which work can share a buffer. |
| Connect outward over WebSockets | [SocketClient](../SocketClient/README.md) · [handler](../SocketClient/components/outbound/include/outbound.hpp) | Own one connection task. Define limits for assembling a message, detecting a dead peer and rejecting commands across sessions. |
| Handle a delayed sensor | [UART owner](../Gnss/Backlog/README.md) · [deadline policy](../TimerWake/Deadline/README.md) | Check age before assigning a receive timestamp. Decide when to skip a sample and how many times to wait. |
| Sleep with a radio listening | [Wio interrupt](../LoRa/IrqWake/README.md) · [paired receiver](../LoRa/PacketWake/README.md) | Keep switch outputs valid during sleep. Check the wake cause, the radio event and the application decision separately. |
| Send a bounded HTTPS request | [Synthetic C6 uploader](../HttpsSample/README.md) | Establish time and server trust, cap the reply and reuse the operation ID if a response is lost. User authentication and persistent history are [separate work](../Experiments.md). |

**Initialize shared resources once.** In these examples [`bench_wifi_start`](../components/bench_wifi/bench_wifi.cpp) already starts NVS, the network stack, the default event loop, Wi-Fi and the USB provisioning task. The [standalone BLE application](../Control/Ble/main/main.cpp) also starts NVS and owns a console. In a combined application, choose one place for this startup and one owner for NimBLE. Avoid waiting for DHCP before starting BLE when BLE must work without Wi-Fi. The [air monitor](../Control/Wifi/Coexist/README.md) intentionally waits for its first Wi-Fi lease.

For a BLE control that must work offline, follow [the light's startup](../ConnectedLight/main/main.cpp). Call `bench_wifi_init_station()` once to initialize USB, NVS, the event loop, networking and the radio. Install the loss handler and output timer. Start one NimBLE host, register services before starting its task and advertise on synchronization. Now call `bench_wifi_join()` on the main task. It can wait for provisioning and the first lease while the host handles local commands. Start HTTP and the outbound client after the lease. Keep `bench_wifi_start()` for a station that can wait before doing anything else. The isolated BLE app's `report`, `command`, console and NVS startup belong to that test fixture.

**Count simultaneous uses of a buffer.** [Preview](../Preview/README.md) permits two viewers. One HTTP server task handles their requests serially. It borrows one scratch buffer per synchronous reply, so a second viewer costs no second JPEG buffer. The producer still needs a separate snapshot because it continues capturing during a send. If you queue sends or hand the buffer to DMA, trace the last use again. Overwriting borrowed bytes in that design could mix two frames.

**Plan the response to overload.** In Preview a third connection can receive `BUSY`. A fourth client may wait for the handshake until its own timeout. Give the client a deadline as well. A second HTTP server handles status independently, at the cost of another task and sockets. Reserve those resources before accepting optional work. Distinguish a queued command from a completed watch. The [BLE queue test](../Preview/SubscriberTest/observe.cpp) also checks what the caller learns when the queue is full.

**Choose the receipt clock before copying a parser.** The [Wi-Fi server](../Control/Wifi/README.md) admits a complete frame. The [outbound client](../SocketClient/components/outbound/outbound.cpp) timestamps the first readable data frame before the blocking read. The BLE callback samples at entry. None measures time in the sender or over the air. Carry the chosen timestamp through reassembly, queues and retries. Use the same monotonic clock for the final decision.

## Work through a combination

For an app with a status page, a connection out to a server and local BLE control, open [ConnectedLight](../ConnectedLight/README.md). Read the [owner tests](../ConnectedLight/check.cpp) first. Replace the LED in your design with your own feature and answer three questions.

1. **Who decides?** The [C++ owner](../ConnectedLight/main/light.hpp) recognizes a source and a connection number together. The same number can exist on both transports. Here a BLE connection preempts a remote controller. For a settings editor, rejecting a competing edit or checking a stored revision may be more appropriate.
2. **What survives?** An expired command leaves a connection open. A local disconnect leaves the output off. A displaced socket cannot regain control by sending another packet. The [WebSocket handler](../ConnectedLight/main/main.cpp) and [BLE callback](../ConnectedLight/main/ble.cpp) translate to that one rule. Trace the checks that owner delegates. [Control](../Control/control.hpp) assumes one active connection, one accepted sequence, a signed dial from −100 to 100 and a 250 ms deadline. If either peer may claim after expiry, give each its own sequence history. Keep the other application's deadline intact.
3. **What can prove it?** HTTP observes the state and the pin together. It cannot extend the command's lifetime. In the [interruption recording](../ConnectedLight/results/interrupt-peer.txt), compare LOCAL with WIFI_BACK and ABRUPT with OFF and GONE. Keep status reads passive so a test client cannot make an otherwise broken controller work.

### Change one requirement

Compare [the light](../ConnectedLight/main/light.hpp) with [the desk sign](../ConnectedLight/main/sign.hpp). Both use [the same device adapter](../ConnectedLight/main/device.cpp). The sign accepts brightness from 0 through 100, including a valid zero. The first accepted write holds the output until 500 ms after receipt. The source that stays connected can renew indefinitely. Neither fairness nor authentication follows from a timeout.

| Situation | Light | Desk sign |
| --- | --- | --- |
| A BLE peer connects without writing | It displaces WebSocket control | Nothing changes on the output |
| The command expires | Clear output, retain owner | Clear output and owner, retain each connection's sequence |
| Another source writes while BLE holds | The web peer gets `STALE`. Reconnect after BLE leaves | A valid rival gets `BUSY`. Retry that number after release on the same socket |
| An old holder closes after takeover | Compare source **and** session | Compare both, and check the leaver still owns the output |
| The peer retries a completed write | Reject the duplicate in the same session | Reject even after expiry and a rival's turn. Only acceptance raises the floor |

Run [the sign tests](../ConnectedLight/sign_check.cpp) with `./Examples/ConnectedLight/check.sh`. Change the receipt time by one millisecond around the deadline. Try resetting one shared sequence on each takeover. The old holder's duplicate can become valid again. A parameter for lifetime alone cannot fix that mistake.

A socket callback already knows its session. That is enough to reject delayed work tagged on receipt. A sender that resubmits a serialized request **on a new connection** poses a different problem. The sign also requires a session in the message. Session numbers restart at boot. Include a boot identity and a durable operation identifier where a retry may cross resets. See the [bench exercises](../ConnectedLight/Bench/README.md).

For a producer with several readers, [the air monitor](../Control/Wifi/Recovery/README.md) makes a different choice. Each adapter sees the same last reading, its acquisition time and the outstanding error. The BLE publisher can skip an intermediate update. The recorder needs a durable attempt even when the sensor produces nothing. Decide loss and recovery per consumer before sharing a queue.

## Add a slow consumer to a sensor

Read [a real five-reading run](../Control/Wifi/Upload/README.md) and trace one value at the [call site](../Control/Wifi/Upload/compose.patch). The history assigns one sequence. Its owner releases the lock before publishing to BLE and offering a copy to an independent upload task. One sequence lets the recorder, display, BLE subscriber and HTTPS service disagree in a way we can measure.

| Consumer | What the caller receives | If the consumer falls behind |
| --- | --- | --- |
| HTTP reader | A copy of the latest reading, its age and any fault | Old snapshots can be replaced |
| BLE subscriber | A notification and a readable current snapshot | Refresh state on subscription or expiry |
| WebSocket recorder | The oldest pending row until ACK | Preserve six old rows, count newer drops and retry the same ID after a lost ACK |
| HTTPS worker | A copy of the ID, CO₂ and destination generation | Take one job and queue two. Count a full queue, no destination and a retired destination separately |

The two HTTP clients share [one synchronous attempt](../HttpsSample/main/transfer.hpp). The standalone example and the combined application choose when to call it, schedule another attempt or stop. Giving a library its own task would fix the stack size, queue length and cancellation policy for every caller. Keep those choices with the code that can decide which reading it may lose.

**Try a change.** If the upload is a live gauge, try a single replaceable pending value. If it's the only durable archive, specify which data can be lost on reset, what acknowledges persistence and how the receiver identifies a repeated operation. A higher queue capacity alone doesn't answer those questions. Repeat the blocked-worker experiment and the blocked-recorder experiment separately.

## Can a new caller reuse the behavior?

[One virtual dial](handoff.cpp) accepts a text command and a five-byte BLE write. One owner gives each controlling connection a generation, accepts only current messages and clears the previous command on handoff. A passive reader can distinguish an explicit zero from an expired command. We chose one active writer for this example. An application with several writers needs its own arbitration rule.

Run from the workspace root.

```sh
./Examples/Composition/check.sh
./check.sh air-ble
```

The first command copies only the new caller and three unmodified headers into a temporary directory. The [text parser](../Control/Wifi/main/commands.hpp) and [BLE decoder](../Control/Ble/main/wire.hpp) feed the same [control model](../Control/control.hpp). The original relative include paths require preserving their small directory tree. The test omits the sensor, display driver, SDK and provisioning code. It exercises both takeover directions, malformed or late input, stale disconnects, the 249/250 ms boundary and explicit zero. It models serialized events and the decision at read time. No network packets or GPIOs are involved.

The second command builds the two AirBle roles and runs [a compiler check](check_services.py) for both ESP32-C6 and ESP32-S3. With existing local builds, run `python3 -B Examples/Composition/check_services.py` directly. The two BLE service headers must compile alone and together in either order, with distinct service and characteristic UUIDs. This caught two different constants named `bench::service`. Naming the command service `dial_service` resolved the conflict. The command images rebuilt for C6, Sense and Plus with unchanged lengths and identical bytes outside the embedded ELF digest and image trailer on the 6.1.1 toolchain.

**These checks cover different risks.** Registering and serving both GATT services simultaneously remains a hardware experiment. The two existing apps each supply their own startup and role functions. A combined application would supply one startup path and one advertising policy. Both discovery examples currently expect a single advertised service UUID.

## Move the application and rebuild

Try a second source directory with **no build cache**. Here is the complete source set for the two outbound apps. `ConnectedLight` uses the component from `SocketClient`, plus the command encodings and the small control rule. Both apps share the USB Wi-Fi setup. The consumer does not need the camera, sensor, display, host history or BLE controller application to compile.

Activate your ESP-IDF environment before changing directories. The first two build commands below are for byte comparison. Omit them and the final comparison if you only need to build in a new location. Keep the scratch directory until you have inspected the results.

```sh
./check.sh socket
./check.sh light
other=$(mktemp -d)
tar --exclude=.build --exclude=__pycache__ -cf - \
    check.sh tools/sdk.py Examples/ConnectedLight Examples/SocketClient Examples/Bench/bench.py \
    Examples/components/bench_wifi Examples/Control/control.hpp \
    Examples/Control/Ble/session.py Examples/Control/Ble/main/bench.hpp Examples/Control/Ble/main/role.hpp \
    Examples/Control/Ble/main/wire.hpp Examples/Control/Wifi/main/commands.hpp \
    | tar -C "$other" -xf -
(
    cd "$other" &&
    ./Examples/SocketClient/check.sh &&
    ./Examples/ConnectedLight/check.sh &&
    ./check.sh socket &&
    ./check.sh light
)
python3 -B Examples/Composition/check_paths.py --compare "$other"
```

[The check](check_paths.py) compares both application binaries and ELF files byte for byte. It also checks the digest in each app and looks for the absolute Examples directory. Use the same SDK, flags and source revision in both directories. The initial shared component embedded its checkout path in `ESP_ERROR_CHECK` when built by the second application. The [component build](../SocketClient/components/outbound/CMakeLists.txt) now maps the directory used by `__FILE__` in reproducible builds. The same kind of issue appeared in [AirBle](../AirBle/README.md#reproduce-the-two-images).

The following table describes the build supplied to the independent reviewers. For the updated profiles see [the second caller](../ConnectedLight/Bench/README.md#what-the-c6-ran).

On 14 December 2026 the first copy of ConnectedLight contained a different path, with ELF digests beginning `e86615d1` and `a30b3162`. With the macro mapping, both ELF files and both application images matched their corresponding independent builds. SocketClient's bytes stayed unchanged. The check used ESP-IDF 6.1.1, Espressif GCC 15.2.0 and a 4 MB C6 configuration.

| App | Image bytes | SHA-256 of the application binary |
| --- | ---: | --- |
| SocketClient | 973,488 | `cace024254ae7351a9ece413675b3df900a5909ef835df34f96f3ae69beedd0b` |
| ConnectedLight | 1,352,288 | `d1edbe2ed19207f2452e395db06241ef97682184ac81a9dad8d6b87e37595a5f` |

## How to decide whether the example is good enough

1. **Give a new caller a different job.** Give a person or a coding agent the guide, the example index and an observable goal. Have them build in a clean directory. Record every undocumented dependency, behavior they guessed, file they had to edit outside their application and unrelated feature they had to remove.
2. **Test behavior as features meet.** Start each part alone, then add one at a time. Try a late reply from the previous connection after a replacement, cancellation with work pending and a failing upload while the local status reader is active. Check what the other consumer actually sees.
3. **Run the intended combination on the intended board.** Compare flash, minimum internal heap, largest free block, task stack margins, output timing, frame ages and audio losses with the single-feature runs. Decide the application's acceptable limits before the run. Exercise simultaneous startup, steady traffic, a stalled peer, repeated reconnects and shutdown. Check for a downward trend after warm-up.
4. **Change a requirement.** Replace one input, remove a feature or change a timeout. If doing so requires edits to unrelated transports, record the dependency and try a narrower boundary. Keep a failing test for concrete regressions. Promote shared code when independent applications need the same behavior and failure policy.

[The 94-reading run](../Control/Wifi/Coexist/delivery.html) provides device evidence for concurrent HTTP, WebSocket recording and BLE at one SCD40's rate. The [media trials](../SenseStream/results/README.md) cover video and audio. [Preview](../Preview/README.md) adds BLE and HTTP to the camera workload. A single S3 handling all those roles with TLS and media still needs its own resource measurements. Use test data on an isolated network and follow the [review milestone](../../Research/README.md#dedicated-security-review) before using real accounts or private media.
