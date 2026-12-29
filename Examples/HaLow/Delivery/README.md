# Did a retry count the same reading twice?

Two XIAO S3s delivered a series of 16 generated readings over HaLow. The [sender](exchange.cpp) starts at zero and adds seven each time. Its eight-slot queue lives in NVS. The receiver stores a running total. The most revealing test resets the receiver **after it saves reading 4 and before it replies**. On the next attempt it has to recognize reading 4 and send the reply without adding 21 again.

## The caller's contract

1. Give the series a nonzero run ID. Both ends persist it and check it when reopening. An ID survives a restart. A fresh `SEED` replaces the old series deliberately.
2. The [sender](delivery.hpp) calls `front` and sends one reading at a time. After a timeout it keeps the same run, ID and value. Only `confirm` on a matching acknowledgement may advance a copy of the queue. Refill the free slot, save the copy, then publish it.
3. The receiver calls `accept` on a copy of its ledger. For the next ID, save the new ID, value and total together. For an exact repeat of the last reading, reply again without another save. Refuse gaps, conflicting values and a different series. This works because a single sender has at most one unconfirmed reading on the wire at a time.
4. A failed save leaves durability uncertain. Stop. On a fresh boot, recover the newest valid image before sending or replying. An ordinary restart never creates a replacement series for a missing or broken record.

The sample keeps the [protocol decisions](delivery.cpp), [socket worker](exchange.cpp) and [IDF storage adapter](store.cpp) separate. The one task running the exchange owns the live state and its NVS handle. The C++ value types copy cheaply. A save is explicit and fallible. The [USB commands](main.cpp) select lab faults separately from the wire protocol.

Each datagram is 20 bytes with a `DAT1` or `ACK1` marker, run ID, sequence, value and CRC-32 in network byte order. Both sockets select a single peer, and the receiver reads an extra byte to reject trailing data. The sender waits up to 750 ms for the exact response, including time spent discarding bad traffic. It pauses 250 ms between retries and checks radio readiness. This is a bench service without application authentication. Keep it on an isolated network.

## What happens at the boundary?

| Interruption | Observed after recovery |
| --- | --- |
| Queue full before joining | All 1,024 attempts to advance a pausable source were refused. The first eight readings stayed queued. A continuous sensor would need its own overflow policy and gap count. |
| Receiver withholds ACK 2 | The sender repeats ID 2. The total stays at 7. |
| Receiver reboots before ACK 4 | It reopens at ID 4 with total 42, then acknowledges the repeat. |
| Sender reboots after receiving ACK 6, before saving its queue | The queue still starts at 6. The receiver recognizes the repeat and keeps total 105. |
| Both reboot before ACK 8 | The queue starts at 8. The receiver reopens at 8 with total 196. |
| Both reboot after the last confirmation | The receiver reopens at 16 with total 840. The sender has no queued items and its next ID is 17. |

This demonstration covers repeated **delivery of a stored aggregate**. An external action such as dispensing a product cannot share this commit. It needs its own idempotency or reconciliation mechanism. For multiple independent senders, concurrent requests or a non-pausable source, revisit the identity, retained history and overflow policy before reusing the design.

## When flash disagrees with the return value

The [ESP-IDF partition emulator](NvsTest/README.md) lost the whole one-key record at a particular interruption. At another boundary, a failed setter left the new image visible. The firmware alternates between two 60-byte records, each with a revision, format and integrity check. It recovered the old or new image at all tested second and third write boundaries. It rejects an invalid record even if the other one is readable.

One remaining failure is deletion of the newest acknowledged key. With only the older slot left, this implementation can roll back. An [experimental third key](NvsTest/Floor/README.md) detected that deletion by recording the last committed revision. For 512 healthy saves it increased emulated bytes written from 78,432 to 99,392 and sector erases from 12 to 16. That experiment runs only in the emulator. Neither design proves resilience to arbitrary flash loss. Physical USB resets here occur between completed operations. We did not interrupt power to the chips during a flash write.

## Six runs on the Seeed pair

All six runs ended with **16 readings applied once each, total 840, queue empty**. Both boards reopened that state after the final reset. In each fault run, 21 sends produced 16 new applications, four recognized repeats and one send during the outage that never appeared on the receiver. The [replay](replay.py) checks both logs and the firmware identities against the [default](results/images.json) or [shorter scan](results/scan-images.json) builds.

| Capture in test order | AP held offline | Station scan limit | Sends | AP ready to confirmation of ID 4 | First station join request to confirmation of ID 16 |
| --- | ---: | --- | ---: | ---: | ---: |
| [Uninterrupted](results/clean.txt) | — | Default | 16 | — | 3.387 s |
| [Short interruption](results/faults.txt) | 15 s | Default | 21 | 3.349 s | 39.797 s |
| [Minute 1](results/minute.txt) | 60 s | Default | 21 | 45.394 s | 127.683 s |
| [Shorter scan 1](results/capped.txt) | 60 s | 8 s | 21 | 13.050 s | 90.378 s |
| [Shorter scan 2](results/capped2.txt) | 60 s | 8 s | 21 | 1.965 s | 79.117 s |
| [Minute 2](results/minute2.txt) | 60 s | Default restored | 21 | 9.145 s | 86.285 s |

The runner holds the AP offline after it reopens its ledger at ID 4. Recovery timing starts when the AP reports its IP address and ends when the sender confirms ID 4. Times come from the USB host clock and include buffering. The last column also includes the initial association, deliberate holds and intervening resets.

**A scan interval is a poor application deadline.** The [station change](scan.patch) caps the interval before the [SDK applies jitter](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/include/mmwlan.h#L1202-L1224). The AP image stayed identical. One recovery with the 8 s setting took over 13 s. Give the caller its own deadline and retain unconfirmed data when it expires. Two samples per setting cannot establish a preferred interval, a recovery bound or the battery cost. Range and current draw remain unmeasured.

## Reproduce the tests

From the workspace root, `./Examples/HaLow/Delivery/check.sh` runs the [decision tests](test_delivery.cpp), [two-process UDP exercise](Loopback/check.py), emulator replays and [device replays](replay.py). This does not flash a device. The loopback test kills and relaunches processes using files for storage. The [NVS instructions](NvsTest/README.md) cover real SDK code with simulated write failures.

Use the [Seeed setup](../Link/README.md#pairing-and-recovery) with the proper local radio profile, antennas and installation. These builds and the runner use the US bench. This application replaces the partition table as well as the firmware. Its [partition table](partitions.csv) reserves a dedicated 24 KiB NVS partition after the 2 MiB app. Use dedicated boards. Do not select this image for the [LILYGO pair](../Lilygo.md).

```sh
# Activate your ESP-IDF environment first.
Examples/HaLow/build.sh link 8 US delivery
Examples/HaLow/build.sh link 16 US delivery
# Optional comparison, replacing only the 8 MB station
Examples/HaLow/build.sh link 8 US delivery-8s
```

Use [Bench](../../Bench/README.md#know-which-board-will-change) to identify and flash `sense` (station, 8 MB) and `plus` (AP, 16 MB). Each build prints a scratch directory. Flash its `halow/examples/link/build` subdirectory and keep the verified ELF hashes. Both roles use USB Serial/JTAG for control. UDP ports 42420 and 42421 are private to this station and AP.

Place [trial.py](trial.py) and [pair.py](../Link/pair.py) together on the Linux USB host, or run from `Delivery` in a checkout. Supply the two board selectors and the corresponding 64-digit ELF hashes. Each command below **replaces the previous test series** on both devices. The runner checks both boot identities and the radio profile before issuing `SEED`, generates disposable network credentials in memory and uses `OPEN` for restarts within a trial. Keep other monitors closed.

```sh
runner="$HOME/esp-bench/.venv/bin/python"
"$runner" -Bu trial.py clean "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" > clean.txt
"$runner" -Bu trial.py faults "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" --offline 15 > faults.txt
"$runner" -Bu trial.py faults "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" --offline 60 > minute.txt
```

Require `test idle` followed by `test done`. If the runner is interrupted, reset both boards and verify their idle prompts. A new `SEED` cannot prove the earlier state survived. For a new capture use an image file with the `plus` and `sense` roles and ELF digests in the [archived format](results/images.json). Run `python3 -B replay.py minute.txt --images images.json --outage 60` from `Delivery`. Select 0 for clean or 15 for the shorter interruption. Replay is deliberately strict about the observed sequence. Investigate additional losses before counting a new trace as equivalent.

## What does it cost?

ESP-IDF 6.1.1, ESP32-S3, Xtensa GCC 15.2.0, GNU C++26 and GNU C23 at `-Os`, exceptions and RTTI disabled. Static data sums `.bss`, `.data` and `.noinit` in DIRAM. The differences below compare entire applications with the [final UDP echo builds](../results/link/restore-images.json), so they include different socket and test code.

| Role | App bytes | Change | Static data | Change |
| --- | ---: | ---: | ---: | ---: |
| 8 MB station | 1,152,624 | +2,448 | 29,916 | +48 |
| 16 MB AP | 1,350,144 | +3,744 | 30,124 | +16 |

In the [15-second run](results/faults.txt), the 8,192-byte main tasks reported at least 6,400 bytes of stack left on the station and 6,416 on the AP. Readings were sampled as the worker stopped. They exclude other tasks. Both [station profiles](results/scan-images.json) had the same app size and static data.
