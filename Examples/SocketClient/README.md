# One outgoing WebSocket connection

The XIAO ESP32-C6 opens a connection to a Python peer on the private test network. The peer requests the session number and sends numbered text. The board replies once to each new sequence in that session. A new connection starts a fresh conversation. Its first message can arrive with the HTTP upgrade.

[Application](main/main.cpp) · [Message policy](main/protocol.hpp) · [Client interface](components/outbound/include/outbound.hpp) · [Transport owner](components/outbound/outbound.cpp) · [Python peer](peer.py) · [Composing features](../Composition/README.md)

## Try it

Use an isolated Wi-Fi network with a 4 MB XIAO ESP32-C6. This plain WebSocket example carries test messages without authentication. Keep it inside the lab. [Plan a separate review](../../Research/README.md#dedicated-security-review) before adding external access or real data.

From the workspace root, run the offline checks, then build with the [active ESP-IDF](../../README.md#run-the-checks).

```sh
./Examples/SocketClient/check.sh
# Activate your ESP-IDF environment first.
./Examples/SocketClient/build.sh
```

1. Use the [bench runner](../Bench/README.md#know-which-board-will-change) with profile `c6` and `build=Examples/SocketClient/.build/esp32c6`. Flash the bootloader, large single-app partition table and firmware. [Join over USB](../Bench/README.md#start-a-wi-fi-example). Wait for the lease and `WS ready`.
2. Copy only [peer.py](peer.py) to the Pi. Set `PI_IP` to its address on the bench network. Run `python3 -Bu peer.py --bind "$PI_IP" --rounds 10` there. The script uses the Python standard library. It listens on port 8123 and waits 90 seconds for the first connection.
3. Send `SOURCE <Pi IPv4>` to the C6 over USB. Follow the Pi output and the board console. For a Wi-Fi interruption add `--drop` to the peer command and send `DROP` over USB when the Pi prints `DROP NOW`. That case needs a second terminal if a console reader already holds the port. Release the reader before sending the command.
4. After the Pi prints `PASS`, send `SOURCE 0.0.0.0` to pause. This changes the desired endpoint. If a link is active, wait for its `WS end` line before choosing another source. Once the peer exits, connection errors and increasing retry delays are expected until the endpoint is cleared.

## Read the example as a caller

A short manual exchange in place of the automatic trial, run next to `peer.py` on the Pi, looks like this.

```python
import os
import peer

with peer.listen(os.environ["PI_IP"]) as server:
    with peer.accept(server) as client:
        session = peer.status(client)
        client.send(f"SAY {session} 1 hello")
        client.expect("OK 1 hello")
        client.send(f"SAY {session} 1 again")
        client.expect("ORDER")
        client.close()
```

The Pi can enter the `peer.accept` block as soon as it sends the upgrade response. The C6 may still be waiting to read that response and call `connected`. Wait for one application reply before querying state over another connection. The `peer.status` call above provides that ordering. [ConnectedLight](../ConnectedLight/trial.py) needed the same ordering between WebSocket and HTTP.

`INFO` reports the session, current and minimum internal heap, largest internal allocation available and owner task stack margin. `SAY <session> <sequence> <text>` accepts a nonempty body with a strictly increasing positive sequence. A duplicate or backward sequence returns `ORDER`. A different session returns `STALE`. Malformed application requests return `INVALID`. An accepted request returns `OK <sequence> <text>`.

The session field in the text lets the peer exercise stale-message rejection. Another protocol can use the session already passed to the handler and omit the on-wire field. These unsigned counters identify a conversation during one boot. They reset on reboot. Reconnect before the sequence wraps. Only the peer seeing the response establishes receipt. If a connection breaks after applying a command, the caller must decide how to reconcile the outcome. This protocol provides no durable acknowledgement or automatic resend.

## Combining the client with another feature

Add `Examples/SocketClient/components/outbound` and the [bench Wi-Fi component](../components/bench_wifi/bench_wifi.cpp) to the other project's component search directories. Give the calling component `PRIV_REQUIRES outbound bench_wifi`. Enable `CONFIG_WS_TRANSPORT`. The adapter uses the [WebSocket transport included with ESP-IDF 6.1.1](https://github.com/espressif/esp-idf/blob/v6.1.1/components/tcp_transport/include/esp_transport_ws.h).

For a network-only example, call `bench_wifi_start()` once. If BLE or another service should be usable while waiting for Wi-Fi, call `bench_wifi_init_station()`, start that service, then call `bench_wifi_join()` from the same startup task. This [split](../components/bench_wifi/include/bench_wifi.h) keeps USB, NVS and network initialization in one place. Check each result before continuing and leave console input to the station.

After the first lease, call `outbound::run()` once on an owner task that can block. This example uses the 6,144-byte main task. The owner lives to reset. It dispatches three functions synchronously.

| Callback | Caller responsibility |
| --- | --- |
| `connected(session)` | Start a new conversation after a successful upgrade. Treat the session as local to this transport. |
| `message(session, text, received, reply)` | Apply the application policy once. Borrow both views for the duration of this call. Write 1–128 ASCII bytes into the reply span and return the count. Returning zero ends the session. |
| `disconnected(session)` | Release that session's state before any subsequent successful connection. A different transport may already control the application. |

Keep each handler short. For shared state, copy or apply a decision under the application's lock and release it before returning. The owner writes the response after the handler returns. A failed or short write ends the whole stream. [The SDK writer](https://github.com/espressif/esp-idf/blob/v6.1.1/components/tcp_transport/transport_ws.c) masks client payloads in place, so even the ping and pong buffers are writable. Each attempt gets fresh TCP and WebSocket handles. The WebSocket handle borrows the TCP parent and is destroyed first.

### Check ownership where a command takes effect

This echo conversation belongs to one task and is discarded on disconnect. When a handler changes **shared state or an output**, parse the message first. Take the application's lock. Check `outbound::current(session)` immediately before accepting the connection or applying the command. Check the application's owner and deadline under that same lock. Release the lock before formatting or sending a response.

The [station](../components/bench_wifi/selection.hpp) invalidates its previous selection on a Wi-Fi disconnect event or a changed `SOURCE`. A quick A → B → A change invalidates an old socket even if its address matches again. Repeating the same address leaves the selection unchanged. The [guard](components/outbound/include/outbound.hpp) uses only lock-free 32-bit loads. A callback can start after an earlier transport check passed and the selection changed. This is a point-in-time check. A later station change can still take place, and previously accepted output lasts until application cleanup or expiry. The guard cannot detect a physical link loss before the event arrives, undo a committed command or guarantee delivery. These counters are local to one boot. Keep the check and decision together and discard old session IDs at disconnect.

- In `connected`, skip the claim if the guard is false. A competing BLE owner can also refuse a current socket.
- In `message`, returning zero closes the transport. A nonempty refusal such as `STALE` keeps it open. If a displaced session can never take ownership again, specify which peer closes it. A successful WebSocket upgrade alone cannot settle that policy.
- In `disconnected`, the guard is **already false**. Always call cleanup for the departing ID. Clear shared output only if that ID still owns it.

Time starts at the owner's first observed readability for the first frame, in monotonic milliseconds. A slowly completed command can already be expired when the application sees it. Keep time-sensitive output expiry independent of the socket owner.

## Limits and tests

- The assembly buffer accepts 1–128 printable ASCII bytes in total, with any number of continuation frames within a two-second window. Control frames can interrupt the message. Oversized, binary, empty, out-of-order, timed-out or nonprintable input ends the session before application dispatch. The example deliberately drops the transport on invalid input. A peer-initiated normal close receives a close frame.
- The loop polls in 200 ms slices. The SDK receives a 2,000 ms timeout for connect and upgrade operations and 800 ms for frame I/O. Lower layers can wait separately for multiple parts of a header. These are per-operation settings. A blocked SDK call can postpone cancellation, cleanup and deadline checks.
- Three seconds of idle time prompt a ping. After another three seconds without the expected pong the owner disconnects. On failure the nominal retry delays are 250, 500, 1,000, 2,000 and 4,000 ms, capped there. A complete reply write resets that delay. The peer checks retry spacing through six refused upgrades. The board log records the selected delay. Actual spacing includes scheduling and network time.
- The owner has separate 128-byte frame, assembly and reply buffers on its stack. More memory is used by the SDK, including connection setup. The high-water mark includes these costs when they touch the same stack. There is no application message queue. A slow peer holds up further requests on that socket.

[Host message checks](check.cpp) exercise all 129 split positions of a full message, the expiry boundary, stale sessions and invalid requests. [Transport tests](TransportTest/check.cpp) compile the real adapter as a separate translation unit against scripted SDK calls. They exercise 25 attempts including failed allocation, refused upgrade, interleaved control frames, partial reads, rejected and short writes, lost Wi-Fi during a read, heartbeat failure and recovery. They use the station's actual selection code and interrupt the owner during upgrade, read, connection claim and command acceptance. Both a pause and a quick return to the old address invalidate pending work. A failed write after a valid command still counts as an accepted command. [Peer tests](test_peer.py) use a local socket pair. Run `SANITIZE=1 ./Examples/SocketClient/check.sh` with Clang to add AddressSanitizer and UndefinedBehaviorSanitizer.

## Repeat traffic and interrupted sessions

Copy [soak.py](soak.py) alongside [peer.py](peer.py) on the Pi. Run it on its own with the same port and firmware. Give `--bind` the Pi's individual IPv4 address on the bench network. Wait for `READY`, set the C6 source as above and capture the entire Pi transcript. Allow several minutes. Once you see `PASS`, clear the source.

```sh
python3 -Bu soak.py --bind "$PI_IP" --sessions 101 --warmup 20 --every 5 --messages 20 --interval-ms 100 | tee run.txt
python3 -B soak.py --replay run.txt
```

The peer waits 100 ms between an answer and the next request. Every fifth session it leaves one extra text message unfinished, waits for a matching pong after that fragment, then closes TCP without the WebSocket close exchange. Wi-Fi stays connected. The next connection must reject the previous session ID and accept sequence 1. The last connection must close normally.

Each LINK row records the C6's INFO counters and every numbered round trip in microseconds. `first_us` and `end_us` use the Pi's monotonic clock relative to the first successful upgrade. Recovery spans the end of an interrupted connection through the next first successful numbered reply. It includes the upgrade, INFO and refusal of the stale ID. The total count, duration and longest recovery include warmup. The reported median and maximum round trip, heap samples and minimum observed size of the largest free block exclude warmup. The C6's running heap and stack low-water marks still include startup.

Replay checks continuity, the interruption and recovery schedule, resource consistency, per-message timings and totals. A checksum in the final line covers the plan and all LINK rows. It detects accidental changes. The [offline test](test_soak.py) exercises the same script with a virtual client and clock.

### Small commands and TCP_NODELAY

The [SDK WebSocket transport](https://github.com/espressif/esp-idf/blob/v6.1.1/components/tcp_transport/transport_ws.c#L455-L464) writes the header and payload separately. With small command replies, waiting for earlier TCP traffic can matter. [TCP_NODELAY](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-guides/lwip.html#minimum-latency) disables Nagle's algorithm on one TCP socket. We tried it after each successful upgrade, before handing the new session to the application.

We sent five numbered messages per session, waiting for each response before sending the next. Each run started from a new C6 boot. Every run completed 101 sessions, 505 numbered replies, 20 interruptions and 20 recoveries. The first 20 sessions were warmup, leaving 405 individual round trips per run. The second comparison reversed the order of the two images.

| In run order | Median | p95 | Maximum | Longest recovery | Minimum heap | Stack margin |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Default · [Pi](results/stock-peer.txt) · [C6](results/stock-board.txt) | 48.320 ms | 57.280 ms | 232.690 ms | 443.534 ms | 308,456 B | 4,848 B |
| TCP_NODELAY · [Pi](results/fast-peer.txt) · [C6](results/fast-board.txt) | 5.183 ms | 8.474 ms | 166.145 ms | 309.006 ms | 306,712 B | 4,640 B |
| TCP_NODELAY repeat · [Pi](results/fast2-peer.txt) · [C6](results/fast2-board.txt) | 5.210 ms | 10.035 ms | 129.181 ms | 296.514 ms | 308,056 B | 4,640 B |
| Default repeat · [Pi](results/stock2-peer.txt) · [C6](results/stock2-board.txt) | 48.866 ms | 58.934 ms | 293.983 ms | 457.613 ms | 308,548 B | 4,848 B |

Median, nearest-rank 95th percentile and maximum use the Pi's time from sending a numbered message through receiving its expected reply after warmup. The recovery maximum and resource minima include warmup. The C6 selected a 250 ms retry delay in both configurations. The [paired replay](replay_soak.py) checks the recorded plans, both sides of every session, the timing figures, resource minima, and [file digests](results/soak.sha256). It compares intervals between the board's read errors and the Pi's interrupted closes using each clock's own origin.

**The median fell by about 89% in both comparisons.** Both variants still had individual replies above 100 ms. The patched image's smallest observed stack margin was 208 bytes lower. The difference in minimum heap varied between the two comparisons.

The [firmware patch](results/nodelay.patch) added 128 bytes to the application image, bringing it to 973,584 bytes. The variant's ELF SHA-256 was `dbf18bfb6ba06b6fd8aee5da2f553b8f697f32cf729042dff6f3d9ff2b100910`.

These measurements concern one C6 and one Pi, tiny sequential commands, and plain WebSocket over the bench network. They do not identify the exact packet timing, establish a deadline, or measure packet count, energy, sustained streaming or a busy multi-service board. Retest with the intended traffic and radio workload before adopting the option.

To repeat, first build the standard image. For the variant use a **separate private copy** of the workspace with the same active SDK. The patch changes a shared adapter, so keep it out of the tree used to build other applications. From the root of the private copy run the commands below. The [host patch](results/socket-test.patch) adds fake socket operations and exercises a missing socket, a failed option and a changed source during setup. It only affects the host tests. A fresh build from the firmware patch reproduced the variant’s ELF and binary byte for byte.

```sh
git apply Examples/SocketClient/results/nodelay.patch Examples/SocketClient/results/socket-test.patch
./Examples/SocketClient/check.sh
./check.sh socket
```

For each run, flash the corresponding image and use the same Pi command. The listener runs once per trial. Stop the source and start a fresh listener for the next boot.

```sh
python3 -Bu soak.py --bind "$PI_IP" --sessions 101 --warmup 20 --every 5 --messages 5 --interval-ms 0
```

### A complete 301-session run

The [Pi](results/paced-peer.txt) received 6,020 exact numbered replies in 529.073 seconds. Every one of the 60 partial-message interruptions was followed by a refusal of the old session ID and a successful fresh request. The [C6](results/paced-board.txt) recorded 60 read failures and 241 normal closes. Its final session closed normally. The longest measured recovery took 504.650 ms.

This was a fresh boot using the current default image, with a 20 ms pause after a reply before the next numbered request in that session. After the first 25 sessions, 5,520 measured replies had a median round trip of 48.054 ms, p95 of 59.748 ms and maximum of 809.271 ms. There were no missing replies in this run. The slowest reply took much longer than the median. Keep time-sensitive output expiry independent of a network round trip.

Free internal heap at the first INFO after warmup was 315,880 bytes. It ranged from 315,632 to 315,908 bytes and ended at 315,900 bytes. Minimum internal heap reached 308,288 bytes and the smallest reported owner stack margin was 4,848 bytes. These measurements describe one isolated client under this traffic plan.

To repeat, use the same Pi setup with the command below. Keep both recordings on their respective hosts until the trial finishes so that a lost monitoring connection cannot truncate the evidence.

```sh
python3 -Bu soak.py --bind "$PI_IP" --sessions 301 --warmup 25 --every 5 --messages 20 --interval-ms 20
```

### Interrupted capture

[Pi records](results/prefix-peer.txt) · [C6 records](results/prefix-board.txt) · [Capture errors](results/prefix-capture.txt) · [Paired replay](replay_soak.py)

The first paced run is **incomplete**. The plan requested 301 sessions with 20 messages each, 20 ms between a reply and the next request, and an interruption every fifth session. We have 278 complete sessions, 5,560 numbered replies and 55 confirmed recoveries over 495.191 seconds. Both SSH capture streams ended with broken pipes. The C6 log stops at the opening of session 279. These observations do not establish whether the application failed, finished or kept running. The replay requires that exact stopping point and both capture errors. The normal completion check refuses this recording.

Across the first 25 sessions the median round trip was 48.056 ms and the longest was 1,570.519 ms. The 5,060 subsequent replies had a median of 48.029 ms and a maximum of 713.457 ms. Free heap sampled by INFO after warmup ranged from 315,648 to 315,916 bytes. Minimum internal heap reached 308,292 bytes and the smallest reported task stack margin was 4,848 bytes. The board printed a read failure after each intentional partial close. Its next session always recorded 22 replies including INFO and STALE. Radio identifiers and SSH host names are redacted.

## C6 build measurements

The current build includes the optional provisioning notice. Its application image is 973,456 bytes with 562,544 bytes free in the partition. The ELF SHA-256 is `0af1c8820e49bdaf3b298f4f65d95d295deaee91467126d7c118230d473aedb8`.

The intermediate revision used for the interrupted capture included the generation guard and split station startup. It built to 973,440 bytes with 562,560 bytes remaining. The map attributed 1,916 flash bytes and eight static bytes to `liboutbound.a`, and 2,834 flash bytes and 21 static bytes to `libbench_wifi.a`. The linker omitted the unused shared-state query `outbound::current` from the isolated client. Applications that call it pay its additional code cost. The ELF SHA-256 was `5134e7e680deb9e3e01bae7a88f3a2a0f64dcd9891e33ce28425b789d330ca0b`.

The original application image was 973,488 bytes with 562,512 bytes remaining in its partition. ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, GNU C23, size optimization, exceptions and RTTI off. The linker map attributed 1,946 flash bytes and four static bytes to `liboutbound.a`. The SDK TCP transport archive contributed 8,563 flash bytes. These are linked archive contributions for this application. A second application may already use some of the dependencies.

Inspect the same map with `python3 -m esp_idf_size --format csv --archives Examples/SocketClient/.build/esp32c6/socket_client.map` after activating the SDK. The linked ELF SHA-256 is `0624d1149a47ce7d0af6a546c24064409f7f4f5f27e415b8205ec77e15608df5`.

## What happened on the Pi and C6

These three trials used the original image above on a XIAO ESP32-C6. The peer saw both a three-frame message with an interleaved ping and a single 128-byte message split across TCP writes. It sent two additional messages together, interrupted the next message, rejected six HTTP upgrades, and required the old session to return `STALE` after reconnection. The newly connected session then answered a fresh request and completed a normal close.

| Capture | What the peer observed | What the C6 recorded |
| --- | --- | --- |
| First Wi-Fi interruption · [Pi](results/first-peer.txt) · [C6](results/first-board.txt) | Timed out waiting for the old TCP connection to close. No recovery was confirmed. | The board ended session 12, rejoined Wi-Fi and logged two attempts that waited for the HTTP upgrade response. |
| Repeated connects · [Pi](results/steady-peer.txt) · [C6](results/steady-board.txt) | 51 successful upgrades. All 800 numbered requests in the final 40 sessions received their exact replies. | All 40 steady sessions submitted 21 responses apiece including the initial INFO and closed normally. The client retried after the Pi exited. |
| Corrected Wi-Fi interruption · [Pi](results/rejoin-peer.txt) · [C6](results/rejoin-board.txt) | Accepted a replacement while the old socket still lacked an observed close. Session 64 replied to INFO and a new numbered request. All 240 subsequent steady requests passed. | Session 63 ended. Three connection attempts failed before the new lease, then session 64 upgraded. This run continued the same boot from session 52 through 76. |

**The first failure changed the receiver.** A peer waiting only for EOF can leave a replacement connection waiting on its own listener. [The correction](results/drop-listener.patch) waits for either event. The Pi checks the new session number and verifies a reply before releasing its old socket. This continuous USB capture was possible for the steady run. Sending DROP required closing and reopening the console on the other two runs. The first run lacks the board's end events for sessions 10 and 11 and the beginning of session 12. The corrected run lacks the end of 60, all of 61 and 62 and the beginning of 63. The Pi saw those sessions. Only the steady recording establishes every close reason through the eight invalid, oversized and stalled input cases and the failed heartbeat.

In the steady run the Pi measured 509, 1,011, 2,013, 4,017 and 4,021 ms between the refused upgrades. After a successful reply, the C6 returned to the 250 ms retry delay. After the last trial a final failed connect reported its outcome after the console accepted the pause command. Depend on the session's disconnect callback to release ownership.

**Measure after warm-up.** Free internal heap at INFO began at 319,036 bytes and settled to 315,856 bytes at all of the final 20 INFO requests of the 51-session run. Minimum internal heap was 306,836 bytes. The smallest reported largest free block was 294,912 bytes. The main task reported at least 4,848 bytes of unused stack. This is evidence for these reconnects at this load. Longer runs, concurrent clients, TLS and end-to-end command latency need separate measurements.

Many early connections reduced free heap by 212 bytes apiece. [The compiler probe](pcb_size.py) measured a 208-byte TCP control block before allocator overhead. This build permits [16 active TCP control blocks](https://github.com/espressif/esp-lwip/blob/c6f2f878e7b0f86033214b85547d579be43351e3/src/core/memp.c#L261). [lwIP retires TIME_WAIT entries](https://github.com/espressif/esp-lwip/blob/c6f2f878e7b0f86033214b85547d579be43351e3/src/core/tcp.c#L1459) after twice the configured 60-second maximum segment lifetime. Run `python3 -B Examples/SocketClient/pcb_size.py` after the build to repeat the size check.

After the corrected interruption run we paused the endpoint and sent `STATUS` over USB twice. [Two captures](results/idle.txt) about 132 seconds apart by file timestamps reported 317,524 then 320,748 free bytes, a gain of 3,224 bytes. Compare these two readings to each other. `STATUS` uses `esp_get_free_heap_size()` and the console task's stack, while `INFO` uses the internal byte-addressable heap and the socket task's stack. The plateau and later recovery fit temporary TCP state. These counters cannot identify individual allocations.

[Replay](replay.py) checks the order of events, terminal reasons, counters, retries and known USB gaps. It also compares the seven archived texts with [their saved digests](results/SHA256SUMS). [Negative tests](test_replay.py) separately rejected 1,097 single changes without using those digests. The archived board transcripts retain the firmware digest, application rows, selected network state changes and transport errors. They omit setup chatter, network identifiers and Wi-Fi driver diagnostics. Peer traceback paths are shortened. Fresh trials use the live peer's checks. Their exact timing and resource figures can vary.
