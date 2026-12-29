# Six BLE control sessions before Wi-Fi provisioning

The [C6 light](../../main/main.cpp) starts its timer and BLE service before waiting for credentials. Can a local user keep working while the network is unavailable?

**All six HOLDs completed before the C6 joined Wi-Fi.** In [184.451 seconds of USB observations](run2.txt), the 8 MB XIAO S3 Sense connected six times. Each time it sent 300 nonzero commands, checked rejection of two old sequence numbers, read the output, sent zero, checked the off pad and disconnected. No expiry or active cutoff was reported. The S3 camera and microphone stayed idle.

| Observation | Measured value |
| --- | --- |
| Accepted requests | 1,800 at 60% and six at zero |
| Deliberate rejections | 12 old sequence numbers |
| Sense ATT round trips for nonzero requests, min / median / max | 19.116 / 24.142 / 44.214 ms |
| Largest C6 interval between accepted writes in one session | 120.208 ms, ending at sequence 295 |
| Largest timer callback interval wholly within one lit period | 5.395 ms |
| Largest timer callback interval since boot | 119.903 ms |
| Longest on interval observed in software | 29.969533 s |
| [Final state](window.txt) | Idle, off, six departures, zero cutoffs |

A requested value of 60 turns this LED on. The readback checks the GPIO pad. None of these times establishes the light output or a worst-case response bound. The [timing counters](../../main/timing.hpp) retain the sequence at the largest accepted-write gap. That sequence occurs on all six connections, so the counter cannot identify which one held the maximum.

Only after the sixth departure did the operator provision Wi-Fi on the same boot and collect [the timing counters](timing.json). The all-time maximum includes boot, idle time and provisioning. The lit-only maximum compares adjacent timer callbacks within the same lit interval and excludes partial intervals at either edge. The larger all-time gap cannot be attributed to a particular event from these counters.

## Verify the recordings

From this directory run the offline checks.

```sh
python3 -B replay.py
python3 -B test_trial.py
```

The [replay](replay.py) uses the [live command decisions](trial.py) and the [isolated HOLD checker](../../../Control/Ble/session.py). It checks issued commands, both disconnect observations, image identities, application counters and all ATT results. It requires the periodic C6 readiness messages throughout the trial and a fresh matching pair after the sixth departure. The first post-drain pair and the final HTTP response share peer tag `9a2bbe40`. This temporary public name distinguishes this boot on the bench. It does not authenticate the board. [Checksums](results.sha256) cover the saved bytes separately from the [damaged-input tests](test_trial.py).

The [first attempt](failure.txt) ended early. The monitor saw a buffered readiness pair and issued HOLD while the USB stream still contained partial lines. The C6 connection row began `WIFLIGHT BLE connected`. The Sense completed one HOLD, then the monitor [refused the unmatched departure](failure.err). That attempt is excluded from all six-session results. A [C6 probe](probe.txt) reset the board for the retry. The revised monitor preserves the initial bytes, drains 1.25 seconds and requires a new complete tag and identity pair before sending HELLO.

## Repeat on the isolated bench

Build from the workspace root with ESP-IDF 6.1.1, GCC 15.2.0, GNU C++26 and `-Os`. The runner checks both archived ELF identities. A different build needs its own verified identities and separate evidence.

| Role | Build command | ELF SHA-256 |
| --- | --- | --- |
| 4 MB C6, timing | `./check.sh light timing` | `e7e612372bd7fea7616e23774b867100e22d6ffe23c249fc8f61f1338a346877` |
| 8 MB Sense, [bench controls](../../../Control/Ble/README.md#optional-8-mb-sense-bench-controls) | `./check.sh ble bench` | `d027c2fedb1f9e9c59e08622828b4ad805c0f70b6b7ed62f4e43eba2b71d8b98` |

1. Flash the matching builds using the [bench tool](../../../Bench/README.md). Start the timing C6 on a fresh boot and leave it waiting for credentials. Keep other controllers and USB monitors closed.
2. From this directory, run the commands below with the USB host and two verified selectors. Allow up to six minutes. The runner takes each USB lock separately. It writes only to the Sense. A command requires both the Sense result and the C6 departure before the next HOLD can start.

```sh
python3 -Bu trial.py --host "$USB_HOST" --sense "$SENSE_ID" --c6 "$C6_ID" > capture.txt 2> capture.err
python3 -B replay.py capture.txt
```

3. After success, provision the C6 privately using the bench join command. Keep the same boot and leave the WebSocket peer stopped. From the test network, use the assigned C6 address to save its state and timing, then bring the two files alongside the USB capture.

```sh
state=$(curl -fsS --max-time 4 "http://$C6_IP/state")
curl -fsS --max-time 4 "http://$C6_IP/timing" > fresh.json
printf 'FINAL %s\nWINDOW %s\n' "$state" "$(cat fresh.json)" > fresh.txt
python3 -B replay.py capture.txt --timing fresh.json --window fresh.txt
```
