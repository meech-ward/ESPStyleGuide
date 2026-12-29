# Does the panel recover after losing the monitor?

Across three 24-poll runs the monitor and panel recovered from **all six requested disconnects**. Every time, the panel retained the previous value, marked it offline and then showed a newer conversion over a newly opened connection. The reusable blocks all showed a later live poll on a carried connection. Replay the six interruptions with `Examples/AirDisplay/check.sh` from the workspace root.

| Run | Mode | Lease after DROP | First live view after DROP | Consecutive offline polls | Extra failures within this block |
| --- | --- | ---: | ---: | ---: | --- |
| [1 log](results/pass1.txt) | Fresh | 2.325 s | 2.675 s | 1 | None |
| [1 report](results/pass1.json) | Reuse | 2.225 s | 2.774 s | 1 | 17, 20 |
| [2 log](results/pass2.txt) | Fresh | 2.233 s | 2.774 s | 1 | 11 |
| [2 report](results/pass2.json) | Reuse | 2.228 s | 4.989 s | 2 | 18 |
| [3 log](results/pass3.txt) | Fresh | 2.875 s | 4.697 s | 2 | 1, 2, 8 |
| [3 report](results/pass3.json) | Reuse | 2.323 s | 2.735 s | 1 | 14, 15 |

**Keep observing after the first live response.** In run 2 the monitor regained its lease, the panel failed a second time, poll 17 showed a new reading, and 18 failed again. The first later live poll on a carried connection was 20. The nine extra failures in the table include attempts before and after the target windows. Assigning every failure to a deliberate interruption would overstate its cost. Three observations per mode establish the recovery path on these boards, with too few trials to rank reliability.

## Repeat the test

Run this **after** the [uninterrupted comparison](../README.md#compare-new-and-persistent-connections). Keep the ordinary Room Monitor C6 and the `panel-reuse` C6 joined to the isolated test network. Leave other clients unchanged. End both USB readers. Each port needs an exclusive reader. No firmware change, reset or password is needed.

The [driver](recover.py) clears and restores the **panel’s** source. It sends two `DROP` commands to the **sensor’s** station. The [ordinary Wi-Fi task](../../components/bench_wifi/bench_wifi.cpp) schedules another connection attempt after about a second. Each interruption can break other clients and cost an upload. Avoid the delayed-rejoin profile. The monitor must regain its original IPv4 address.

On the Linux USB host keep `recover.py` beside [run.py](../../OfflineStorage/Endurance/run.py) and [bench.py](../../Bench/bench.py) with pyserial available. Set `panel` and `sensor` to the respective USB digests and `sensor_ip` to the monitor's current private IPv4 address. Set `boot` to the monitor's 16-hex boot ID from its earlier `ROOM boot=` or the previous live `DISPLAY` row. Use a new path each run.

```sh
python3 -Bu recover.py --id "$panel" --monitor "$sensor" --source "$sensor_ip" --boot "$boot" --log recovery.txt
```

Allow about 40–70 seconds for 24 polls, with a deadline near three minutes. The display continues polling afterward. A successful capture only means the window ended. Copy the file to the build host and run the [offline check](recovery.py) from the repository root.

```sh
python3 -B Examples/AirDisplay/Reuse/test_recovery.py
python3 -B Examples/AirDisplay/Reuse/recovery.py recovery.txt > recovery.json
python3 -B Examples/AirDisplay/Reuse/recovery.py recovery.txt --check recovery.json
```

## Evidence required for each interruption

1. Start with the first eligible live view in polls 2–5 or 14–17. The second requires a successful carried request that kept its connection. The host aims to send `DROP` 820 ms after observing `FETCH`, before the next one-second wait ends.
2. Require command success and station disconnect reason 8, in either order. The next poll must fail without an HTTP status, display `OFFLINE` and retain the previous identity and values. A quick reconnect may mask a failure. Such a run is inconclusive. Keep it separate.
3. Require a same-address lease, a new connection with a live response and a newer live sequence in that 12-poll block. The first live value may still have the previous sequence. The second block must also show another successful carried request.

The log replaces addresses with `WIFI lease` after checking them. The boot comes from the supplied ID and the panel. A running monitor's `ROOM seq=` rows omit boot, so the checker compares each displayed sequence and all three values with the continuous sensor USB trace. It cannot independently attest the sensor firmware. Elapsed milliseconds measure when the Linux host saw each event relative to writing `DROP`. USB buffering and task scheduling affect them. A lease can appear before a failed request returns. This experiment checks the firmware's view and connection callbacks. It does not measure the physical display, packet timing or archive delivery.
