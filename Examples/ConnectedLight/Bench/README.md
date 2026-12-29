# Two control policies on the same C6

[Back to the light](../README.md) · [Choosing a rule](../../Composition/README.md#change-one-requirement) · [Experiment](experiment.py) · [USB relay](relay.py)

One XIAO ESP32-C6, one 8 MB S3 Sense, one isolated Pi. The panel can stay attached. GPIO15 is a binary, active-low indicator. The C6 records the requested level and turns the indicator on for any nonzero level. These tests use no PWM, motor, camera or microphone. Only use this on a private bench. Neither wireless control path authenticates the caller.

## Try it on the host first

From the workspace root run `SANITIZE=1 ./Examples/ConnectedLight/check.sh`. Read [the two-writer test](../sign_check.cpp) and then [the adapter check](../DeviceTest/check.cpp). The latter compiles [the actual output code](../main/device.cpp) against a scripted clock, GPIO and network generation. It checks a second BLE handle, a stale network callback, the order of OFF and ON on the same turn, and a non-holder leaving. These are simulated calls. The hardware tests below check real driver behavior separately.

## Try the desk sign

Build with `./check.sh light sign`. The [sign](../main/sign.hpp) has two sessions, one optional claim and a 500 ms lifetime. Each connection remembers its last **accepted** number. A claim starts at the first local receipt of the accepted command. Its expiry releases the sign to either peer and preserves both numbers. A command from the other peer can win at exact equality, even if it arrived shortly before expiry. Its own waiting time counts against its new claim. A busy source can starve a rival by renewing indefinitely.

The Pi accepts an outbound WebSocket. With the sign image, try this sequence over that connection. The example assumes the C6 returned session 7. Each line is a separate ASCII text message.

| Send | Expected reply | Why |
| --- | --- | --- |
| `SESSION` | `SESSION 7` | Number assigned to **this socket** on this boot |
| `STATUS` | `STATUS idle 0 0 0 0` | No holder, absent value, pin off |
| `SET 7 1 0` | `APPLIED` | Zero holds the sign dark |
| `STATUS` | `STATUS web 7 1 0 0` | Current, value 0, pin off |
| `SET 7 1 60` | `ORDER` | A duplicate cannot renew a claim |
| `SET 7 2 60` | `APPLIED` | A new sequence renews the claim |
| `SET 7 3 60` while BLE holds after that claim expires | `BUSY` | No number consumed |
| `SET 7 3 60` after BLE releases | `APPLIED` | Same socket, same sequence, now eligible |
| `SET 7 4 10` repeated on a new session | `STALE` | Queued text from a different connection |

The sign accepts levels 0 through 100. Start numbering at 1. Increase after acceptance and reconnect before a 32-bit wrap. The [light](../main/light.hpp) instead accepts a signed dial and `SET <sequence> <percent>`. The sign deliberately adds a session to the text to demonstrate resubmission across connections. Neither protocol carries a boot identity. Do not treat a session number as authorization or as a durable deduplication key.

Both images serve `GET /state` and `STATUS`. The latter replies with holder, holder's session, current flag, percent and GPIO state. The [seven-byte BLE read](../../Control/Ble/main/wire.hpp) reports level, pin, three low-byte counters and a little-endian expiry age. It cannot distinguish an idle sign from a current zero. Use HTTP or socket status for that decision. BLE writes have the same five-byte format for both images. ATT errors 0x80, 0x81, 0x82 and 0x83 indicate order, range, stale and busy. The receiver associates a write with its current BLE handle inside the callback.

## Reproduce the radio tests

Build the central with `./check.sh ble bench`. Flash `Examples/Control/Ble/.build/esp32s3-bench` on the Sense. Use [the bench helper](../../Bench/README.md) to identify boards and verify flash sizes. Set the two USB selectors from that inventory, with one console owner per board. The selectors are different from the C6's eight-character BLE boot name.

| Trial | C6 build | What to look for |
| --- | --- | --- |
| `sign` | `./check.sh light sign` | A zero holds, both directions of competition, a rejected duplicate, a delayed fragment and release on exit |
| `sustain` | Same sign image | Thirty web renewals, a long BLE hold, a successful retry on the original socket and an old holder leaving during a new claim |
| `cut` | `./check.sh light timing` | Wi-Fi drop under a lit web command, active BLE termination, a scheduled C6 host reset and reattachment |
| `hold` | Same timing image | A BLE hold during Wi-Fi loss and rejoin, every HTTP poll, then the difference between the displaced and fresh sockets |

The timing image alone exposes `GET /timing` and schedules a NimBLE **host** reset once per boot, about 110 ms after accepting the BLE pair (sequence 77, value 73). This exercises the SDK reset and resynchronization path. It does not induce a radio hardware fault. Keep this image on the bench.

For each trial use a fresh C6 boot with `Examples/ConnectedLight/.build/esp32c6-sign` or `esp32c6-timing`. Join the private network over USB. Leave SOURCE unset and release both consoles. On the Pi keep `ConnectedLight/Bench/experiment.py`, `ConnectedLight/trial.py` and `SocketClient/peer.py` under one directory. From the development machine run the following with your USB host, addresses, Pi path and selectors. The Pi command must have an unbuffered, bidirectional standard input and output. Set `TRIAL` to a row above.

```sh
python3 -Bu Examples/ConnectedLight/Bench/relay.py \
    --host "$USB_HOST" --sense "$SENSE_ID" --c6 "$C6_ID" --source "$PI_IP" -- \
    ssh -T "$PI_HOST" "cd '$PI_DIR' && python3 -Bu ConnectedLight/Bench/experiment.py $TRIAL $C6_IP --bind $PI_IP" \
    > "$TRIAL.log"
```

The relay supplies SOURCE only after the Pi listener opens. It waits for the actual command results on both USB connections and clears SOURCE on completion. Record the two verified ELF lines with the transcript. Check for a passing trial and closed relay. After an interruption verify SOURCE is clear, and reset both boards if a central command is outstanding.

## Reading the counters

The on-device timer records its largest observed interval between callbacks. BLE gap measures time between **accepted writes in the same session** on the C6, including the final zero. The Sense reports separate write round trips. GPIO intervals use device timestamps immediately after the driver writes. These observations do not measure photons or guarantee a maximum electrical pulse width. Zero can expire without any pin change. The HTTP snapshot is passive and may observe the command before a delayed tick clears it.

## What the C6 ran

The two 4 MB XIAO C6 boards used the same binaries. The [Sense central](../../Control/Ble/README.md) used the 8 MB `bench` profile. Static figures below come from the app file and the DIRAM `.data` and `.bss` sections in the ESP-IDF 6.1.1 link maps. They exclude stacks allocated at runtime and do not measure peak consumption. Run `python3 -B Examples/Composition/check_paths.py --profiles` after the four builds.

| Build | App bytes | DIRAM data + bss | ELF prefix |
| --- | ---: | ---: | --- |
| SocketClient | 973,456 | 39,179 | `0af1c882` |
| Light | 1,352,960 | 41,023 | `fd40f082` |
| Sign | 1,353,488 | 41,023 | `1a231f33` |
| Light with extended timing | 1,354,112 | 41,135 | `e7e61237` |

The sign cost 528 more image bytes than the light with the same combined static data size in this build. It shares the drivers and output code. Compare policies on the same feature set. Subtracting the socket client from the sign would include NimBLE, HTTP and GPIO setup as well as the change of policy.

### Evidence

Use `python3 -B Examples/ConnectedLight/Bench/replay.py` for these specific captures. The first two lines identify the firmware at both ends. Relay timestamps show arrival at the development host. The C6 counts expiries and driver edges. The S3 measures its own ATT round trips. Do not combine their timestamps into a single latency.

| Question | What happened |
| --- | --- |
| Can the local peer operate before DHCP? | [Offline](results/offline.txt) shows the repeated USB provisioning prompt, an accepted 60, an expiry at 502 ms, a zero read and a clean release. No network join occurred. |
| Did the output time out or did Wi-Fi loss clear it? | [The first drop](results/cut1.txt) followed a live HTTP snapshot. By the time the USB request arrived, the C6 had already expired the command. ON lasted 252.098 ms. [The repeat](results/cut.txt) issued DROP immediately after APPLIED. One lit web cutoff, zero lit expiries at that point, 143.553 ms ON. |
| Can the C6 release a BLE owner? | [The same repeat](results/cut.txt) recorded three nonzero BLE cutoffs. The middle one included a scheduled NimBLE reset, host sync, loss at the central and a new link. The C6 boot and WebSocket session survived. The old socket still needed replacement to write. |
| How close was the link to the deadline? | [Hold](results/hold.txt) recorded 300 nonzero writes, one zero, 30.088364 s lit and no expiry through Wi-Fi loss. The Sense's longest successful nonzero round trip was 89.128 ms. The C6's largest accepted-write gap was **210.014 ms**. Only 39.986 ms separated that observed gap from the nominal 250 ms lifetime. The gap alone excludes time between receipt and the decision. |
| What does a successful reply prove? | [A late HTTP read](results/sign1.txt) saw idle after BUSY. [A late BLE read](results/sign2.txt) saw zero after APPLIED. The C6 had expired at 503 and 504 ms. [The passing sign trace](results/sign.txt) checks the claim promptly, exercises valid zero and takeover in both directions, rejects an expired fragment and refuses old serialized text on the next connection. |
| Can the same socket reclaim the sign? | [The sustained trial](results/sustain.txt) renewed 30 times in 3.050 s without expiry. BLE took the sign later. The original socket received 103 BUSY replies to sequence 31. It retried 31 successfully after release. Closing that socket during a later local claim left 60 intact. The C6 expired it at 501 ms. |

**Keep the counterexample.** In [another sustained trial](results/sustain4.txt) the Pi got all 30 APPLIED replies in 12.370 s. The C6 recorded **six expiries**. The loop aimed for 100 ms between starts but waited for each reply. A delayed acknowledgement can exhaust the renewal budget. A burst of late commands cannot repair an interval the caller already missed. The failed run used the C6 with the panel, the passing run the C6 with the SCD40. Both peripherals were unused. Radio conditions, timing and the physical unit varied. These runs cannot identify the cause of the difference.

The first timing captures used the 1,354,000-byte build `cd6c547c`. Its maximum callback gap included startup. In the successful drop trial the maximum was already 123.316 ms **before** the first nonzero command. The next timing build adds `lit_tick_us` for pairs of callbacks within one lit interval and `gap_at` for the sequence that ended the longest accepted BLE gap. Historical replays continue to require their original schema and image.

## Traffic during a local hold

Start with [six BLE connections before Wi-Fi provisioning](LongBle/README.md). After the last disconnect we joined Wi-Fi on the **same boot** and read the C6 counters. They agreed with the 8 MB Sense on 1,806 accepted writes and showed 12 driver edges, six departures and zero expiries. The largest interval between accepted writes in a single connection was 120.208 ms. That baseline used the display C6 with its panel idle.

Next we used the C6 with the SCD40 attached but idle. The S3 sent 300 values of 60 at nominal 100 ms intervals, two deliberate repeats and a final zero. While BLE held the light, the Pi polled HTTP and sent competing WebSocket commands for 24 seconds. Each of those commands should receive `STALE`. The metric is time until that refusal reaches the Pi. It includes time on both machines and the link.

| Measurement | [Default](results/pressure-stock.txt) | [TCP_NODELAY](results/pressure-fast.txt) |
| --- | ---: | ---: |
| In-window HTTP samples / WebSocket refusals | 72 / 208 | 86 / 411 |
| Median / p95 refusal time | 102.061 / 131.470 ms | 30.384 / 76.957 ms |
| Slowest refusal | 1,333.921 ms | 837.495 ms |
| Slowest accepted nonzero BLE round trip on the S3 | 124.133 ms | 89.135 ms |
| Longest interval between accepted writes on C6 | 149.772 ms before 125 | 194.798 ms before 257 |
| Longest timer interval while lit / since boot | 7.228 / 119.838 ms | 7.408 / 113.930 ms |
| Driver ON interval | 30.043379 s | 30.044216 s |
| C6 internal heap minimum / HTTP stack margin | 234,904 / 4,244 B | 232,992 / 4,244 B |

Both C6 boots recorded 301 writes, two edges and zero expiries. The latter gap at 257 includes work on the S3 between accepted requests. A round trip times just one transaction. A long callback interval during startup tells little about the time the output was on. Check both windows.

### Repeat the comparison

1. Run the timing build as for `hold` above. Copy [pressure.py](pressure.py) to the Pi next to [experiment.py](experiment.py). In the relay command replace `experiment.py $TRIAL` with `pressure.py` and save a fresh log for each image.
2. Build a second copy with the [small socket change](../../SocketClient/results/nodelay.patch) applied from its root using `patch -p1 < Examples/SocketClient/results/nodelay.patch` followed by `./check.sh light timing`. Flash and repeat. With ESP-IDF 6.1.1 and GCC 15.2.0 the C6 image grew 128 bytes to 1,354,240 bytes (`3decbdd3`). Keep the standard app unchanged for comparison.
3. Check the relay ended cleanly, BLE released the owner and only a fresh socket could regain control. Compare per-session and per-boot maxima separately. Run `python3 -B Examples/ConnectedLight/Bench/pressure_replay.py` and [the mutation tests](test_pressure.py) for the archived pair.

The Pi kept one request per protocol in flight, with at least 50 ms between command starts and 250 ms between HTTP poll starts. It skipped missed slots. Faster replies allowed more traffic, so these runs did **not** hold the number of requests constant. One pair measures this workload. See also [four isolated runs in reversed order](../../SocketClient/README.md#small-commands-and-tcp_nodelay). We did not capture packets or measure energy. Choose a socket setting on the evidence from the actual application. Keep expiry local even if the median is excellent.
