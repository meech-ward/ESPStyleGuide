# How much audio survives a playout deadline?

A packet can reach the listener intact and still miss its turn. This host experiment models a continuous 16 kHz mono stream over the [isolated Ethernet bridge](../README.md). It sends a synthetic ramp every 20 ms and scores four playout delays against the **same** arrivals. It never opens a microphone or speaker.

## What crossed the LILYGO bridge?

On 20 December 2026, the [two T-Halow boards](../results/physical/README.md) carried UDP between two Linux namespaces on one host. In a 10 s run with one brief pause, **every block reached the receiver**. A 20 ms playout deadline would still have left a 140 ms gap. The 160 ms delay covered this pause at the cost of 140 ms extra latency and up to 4,480 more bytes of PCM.

| Trial | Read / sent | p95 read lag | Worst read lag | p95 spacing error | Late at 20 / 40 / 80 / 160 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Baseline](results/normal.json) | 500 / 500 | 2.929 ms | 11.030 ms | 426 µs | 0 / 0 / 0 / 0 |
| [Pause reads](results/pause.json) | 500 / 500 | 3.055 ms | 140.693 ms | 635 µs | 7 / 6 / 4 / 0 |
| [Start during interruption](results/startup.json) | 1,265 / 1,750 | 691.923 ms | 1,843.067 ms | 19,811 µs | 84 / 83 / 81 / 79 |
| [Interrupt live audio](results/live.json) | 1,164 / 1,750 | 10.837 ms | 15.298 ms | 1,385 µs | 0 / 0 / 0 / 0 |

The pause lasted 140.118 ms starting 3.321 s into the trial. The receiver read blocks 166–172 too late for 20 ms playout. At 80 ms, blocks 166–169 still missed, leaving 1,280 samples uncovered. The p95 hides this short burst. Check the longest gap before picking a delay.

### No usable link at startup

We tried to interrupt a live 35 s stream. The [coordinator](results/startup-events.txt) gave the network job a four-second lead before withdrawing the AP. The [USB log](results/startup-usb.txt) confirms disconnection and rejoin. **No packets were read before the interruption.** Process launch, namespace setup and a two-second startup wait all consume lead time. The network log and coordinator have separate time origins. This trial cannot establish recovery time from a live stream.

The sender accepted all 1,750 writes. The first read was block 471 at 11.263 s. Blocks 0–470 and 550–563 never arrived by the cutoff. Blocks 471–549 arrived too late even for 160 ms. That leaves the first 564 playout slots empty, **11.28 s** at 20 ms per block. The next 1,186 all met that deadline. A large buffer alone cannot fill an outage. For live playback, discard stale arrivals and preserve the current position. For a recording, track and recover missing ranges separately.

### Interrupt a live stream

A [15 s lead](results/live-events.txt) gave us 591 consecutive blocks before the gap. The [USB trace](results/live-usb.txt) shows the AP withdrawal, two disconnected observations and reassociation. The sender skipped **zero** blocks, started each attempt within 2.741 ms of schedule and got 1,750 successful local writes. The receiver saw block 590 at 11.803 s and then block 1,167 at 23.353 s. The 576 missing blocks between them leave **11.52 s of continuous silence** if the player substitutes zeros.

After the gap, 573 more blocks arrived through the final sequence, with ten isolated misses. All 1,164 received blocks met the 20 ms deadline. Increasing the delay to 160 ms recovered no samples. The missing counts include the entire path from socket to socket. These traces cannot locate a drop or tie individual blocks to the exact instant of radio reassociation.

## Try it locally

Run in this folder with Python 3.9+ on Linux or macOS. No dependencies or hardware are needed. [The check](check.sh) runs deterministic tests, a short loopback exchange and replay of the archived captures in `results/`. It cross-checks the deadlines with fixed rings of 1, 2, 4 and 8 slots and verifies the [archive checksums](results/SHA256SUMS).

```sh
./check.sh
python3 -B run.py --loopback --seconds 2 --pause-ms 140 > local.json
python3 -B replay.py local.json
```

In the [deterministic pause test](test_audio.py), seven blocks queue while the receiver stops reading for 140 ms. All arrive. The 20, 40, 80 and 160 ms deadlines miss **7, 6, 4 and 0** blocks respectively. The test resumes exactly on a block boundary and counts a tie as late. Live timing varies.

## Measure a physical pair

First follow the [switch setup and isolation checks](../README.md#physical-switch-layout). On the Linux host in the namespace containing the dedicated trunk, use the verified VLAN IDs. The [tagged runner](../tagged.sh) creates and removes both endpoint namespaces.

```sh
../tagged.sh "$TRUNK" 101 102 audio --seconds 10 > baseline.json
../tagged.sh "$TRUNK" 101 102 audio --seconds 10 --pause-ms 140 > stalled.json
python3 -B replay.py baseline.json
python3 -B replay.py stalled.json
```

For existing namespaces on **one host**, use `python3 -B run.py "$RX_PID" "$TX_PID" --seconds 10`. The sender binds 192.0.2.2 UDP port 42421 and the receiver binds 192.0.2.1 port 42420. Both read the same host's monotonic clock. The tagged test allows 2 s for startup and 1 s to drain after the last scheduled interval. Choose 1–90 s and an optional 0–500 ms receiver pause one third of the way through. The pause stops socket reads while the kernel can still queue datagrams. A trial with zero deliveries writes the trace and exits unsuccessfully.

To interrupt audio, follow [Interrupt a transfer](../README.md#interrupt-a-transfer) with `--lead 15 --seconds 8` on the USB helper. The earlier startup attempt used `--lead 4`. Start `../tagged.sh "$TRUNK" 101 102 audio --seconds 35` on the traffic signal. The hold excludes role changes and additional control time. Confirm successful reads before and after the gap before calling it a live interruption. A successful process exit only establishes that at least one block reached the listener and the logs reconciled.

## Read the trace

Each UDP datagram carries a 64-bit run ID and 32-bit sequence in network byte order, then 320 signed little-endian 16-bit samples. That is 256 kbit/s of PCM plus the header and network overhead. The receiver checks the source, length, run, sequence and every sample. The trace stores timing and counts without the PCM.

- TX records one `[time_us, status]` per scheduled block. Each timestamp precedes the send attempt. A block already a full period behind is skipped (−1). A failed send records a positive OS error number. Zero means local UDP acceptance.
- RX records `[sequence, time_us]` immediately after each matching read. Both clocks are relative to the same scheduled start. For concurrent tests, `--with-origin` also records that start as `origin_us` on the host monotonic clock. Compare it only with timestamps from the same clock. Only the first valid copy counts. A first copy below the highest sequence already read is reordered. Rejected datagrams have a separate count.
- `offered = skipped + send_errors + sent`. Of those sent, `sent = received + missing`, including gaps at either end. A missing block had no valid read by the end of the drain. These observations cannot distinguish a network drop from a socket drop or a later arrival.
- `read_lag_us` spans the send attempt to the application read. It includes host scheduling and queuing. `spacing_error_us` is the absolute difference between consecutive sequence numbers' read spacing and 20 ms. Pairs across gaps are excluded. Both show median, nearest-rank p95 and maximum, or null for an empty sample.

[Replay](replay.py) checks event ordering and timing, then recomputes the summary. The modeled consumer runs independently of socket reads. Block N must arrive **before** N × 20 ms plus the chosen delay. A dropped or late block leaves 320 missing samples without shifting future deadlines. For each delay, `received = played + late`. Look at `longest_gap_ms` as well as total missing samples.

| Playout delay | Maximum queued PCM blocks | PCM bytes |
| ---: | ---: | ---: |
| 20 ms | 1 | 640 |
| 40 ms | 2 | 1,280 |
| 80 ms | 4 | 2,560 |
| 160 ms | 8 | 5,120 |

The sender never starts a block early, so the model needs at most one queued block per period of delay. These figures exclude socket buffers, metadata and the block being played. The [four-slot capture example](../../../AudioBuffer/README.md) simulates a producer and a stalled sender on the host. This test estimates deadline misses on one clock. It leaves device clock drift, audio output timing and concealment untested.
