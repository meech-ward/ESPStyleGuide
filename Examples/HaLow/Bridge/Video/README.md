# Can a command get past a video frame?

**Limit how much video a sender can put ahead of a command.** Even an independent TCP connection shares the radio. On our [LILYGO Ethernet bridge](../results/physical/README.md), eight 40 KiB frames in flight left hundreds of milliseconds of work in the path. Allowing only one cut delivered video from about 15 to 10 frames/s and kept every command in the two eight-second trials below 100 ms. Smaller frames let us keep 20 frames/s.

[Compare the 26 short runs interactively](viewer/index.html) or [check six longer runs in both directions](#do-those-results-hold-up-for-longer). The offline viewer changes the deadline or playout delay using the same captures. To regenerate it, run `python3 -B viewer/generate.py`.

These are synthetic application loads between Linux endpoints on one machine. The ESP32-S3s did no encoding or decoding. No microphone, camera, motor or real command was involved.

## What would a viewer see?

We scheduled a frame at 20 Hz and an 11-byte command 25 ms later. Both travel from VLAN 102 to VLAN 101. With **shared** TCP the command queues behind the preceding bytes. With **split** TCP the command has its own socket. The receiver checks the complete payload before returning a credit. When all credits are in use the producer skips the new frame. It never keeps a backlog of frames to send later. The finite test still sends every command, including any delayed by the host scheduler.

Each cell below is **pass A / pass B**. We ran the second pass in reverse order. Each run offered 160 commands. Times are from scheduled command creation to the peer reading the complete command, including any host dispatch delay. p95 uses nearest rank. The deadline is an illustrative budget for this experiment.

| Frame × credits | Command path | Frames received | Command p95, ms | Commands over 100 ms |
| --- | --- | ---: | ---: | ---: |
| No frames | Shared | 0 / 0 | 2.8 / 3.4 | 0 / 0 |
| 12 KiB × 8 | Shared | 160 / 160 | 4.8 / 8.8 | 0 / 0 |
| 24 KiB × 8 | Shared | 160 / 160 | 25.2 / 25.3 | 0 / 0 |
| 40 KiB × 8 | Shared | 126 / 126 | 480.7 / 497.3 | 157 / 157 |
| 40 KiB × 8 | Split | 127 / 126 | 150.9 / 127.5 | 56 / 39 |
| 40 KiB × 1 | Shared | 80 / 80 | 47.5 / 44.8 | 0 / 0 |
| 40 KiB × 1 | Split | 80 / 80 | 45.3 / 46.1 | 0 / 0 |

At 20 fps, 40 KiB per frame alone offers 6.55 Mbit/s against about [4.72 Mbit/s median TCP payload rate](../results/endurance/README.md). The p95 here describes repeated traffic with a fixed phase. Vary the phase, sizes, loss, device CPU time and distance before budgeting an actual control loop.

## What changes when audio plays too?

The [UDP audio sender](../Audio/README.md) runs on the same path. Every 20 ms it offers 320 signed mono samples at 16 kHz. The table counts only the **400 blocks scheduled during video**. Each mixed trace includes extra audio on either side and the measured offset between the two start times. The replay checks the entire audio trace before scoring that window. A block arriving at or after its playout slot misses the slot.

| Frame × credits | Command path | Frames received | Commands over 100 ms | Audio played at 80 ms | Audio missing |
| --- | --- | ---: | ---: | ---: | ---: |
| 12 KiB × 8 | Shared | 160 / 160 | 0 / 0 | 400 / 400 | 0 / 0 |
| 24 KiB × 8 | Shared | 160 / 160 | 0 / 0 | 400 / 400 | 0 / 0 |
| 40 KiB × 8 | Shared | 121 / 119 | 158 / 158 | 78 / 90 | 11 / 2 |
| 40 KiB × 8 | Split | 121 / 117 | 118 / 128 | 57 / 48 | 2 / 7 |
| 40 KiB × 1 | Shared | 80 / 80 | 0 / 0 | 400 / 400 | 0 / 0 |
| 40 KiB × 1 | Split | 80 / 80 | 0 / 0 | 400 / 400 | 0 / 0 |

At 24 KiB with eight credits, **every audio packet arrived**, yet a 20 ms playout delay would have played only 170 and 144 blocks. A buffer can help a brief delay. It cannot fix [a long interruption](../Audio/README.md#interrupt-a-live-stream). In an app, choose a maximum acceptable age per kind of data. Check command expiry at the receiver before applying changes. For a preview, discard stale frames before enqueueing more bytes. A successful socket write alone cannot release a receiver credit.

## Do those results hold up for longer?

The two short passes at 24 KiB with eight credits looked comfortable. We repeated that setting with audio for 30 seconds on shared TCP, reversed direction, then tried one credit or smaller frames. Each row offered 600 frames, 600 commands and 1,500 audio blocks during video. All audio blocks arrived. The playout column counts the ones **late** at 80 ms. Direction is the sender's VLAN followed by the receiver's.

| Frame × credits | Direction | Frames delivered | Command p95 | Worst command | Commands over 100 ms | Audio late |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [24 KiB × 8](longer/sustained-forward.json) | 102 → 101 | 600 | 28.0 ms | 85.0 ms | 0 | 0 |
| [24 KiB × 8](longer/sustained-reverse.json) | 101 → 102 | 600 | 30.1 ms | 136.5 ms | 5 | 8 |
| [24 KiB × 1](longer/bounded-reverse.json) | 101 → 102 | 325 | 27.6 ms | 57.9 ms | 0 | 0 |
| [24 KiB × 1](longer/bounded-forward.json) | 102 → 101 | 316 | 26.6 ms | 113.5 ms | 1 | 3 |
| [12 KiB × 8](longer/lighter-forward.json) | 102 → 101 | 600 | 11.6 ms | 21.7 ms | 0 | 0 |
| [12 KiB × 8](longer/lighter-reverse.json) | 101 → 102 | 600 | 10.2 ms | 88.5 ms | 0 | 2 |

**For this workload, try smaller frames first.** Halving the offered bytes preserved all 20 frames/s while using one credit at 24 KiB skipped nearly half of them. Raising playout delay to 160 ms covered all six runs, with that extra latency paid on every block. Neither the p95 nor the credit limit guarantees a deadline. For example, in the first run the worst command age was 85.0 ms, yet one ACK was already 112.7 ms old at the sender. These six observations cannot separate direction from time-varying radio conditions.

Use `--seconds 30 --path shared --audio` with the sizes and credits above. Swap the two VLAN arguments for the reverse direction. The [longer replay](longer.py) checks all six traces separately from the viewer.

## Repeat the experiment

From this folder run the [tests](test_video.py), both loopback paths and all 26 archived replays, then inspect individual timings as needed.

```sh
./check.sh
python3 -B report.py
python3 -B longer.py
python3 -B replay.py results/mix-a-40-8-shared.json
python3 -B run.py --loopback --seconds 3 --kib 24 --credits 8 --path shared --audio > local.json
python3 -B replay.py local.json
```

Only on a [verified isolated trunk](../README.md#physical-switch-layout), use one invocation per run. Omit `--audio` to run the first table. Change `--kib`, `--path` and `--credits` to select a row.

```sh
../tagged.sh "$TRUNK" 101 102 video --seconds 8 --kib 40 --credits 1 --path split --audio > mixed.json
python3 -B replay.py mixed.json
```

[The sender](run.py) and both namespaces use the same host monotonic clock. Each row is a sequence number and a decision time in microseconds relative to video start. Accepted rows append the peer completion time and local ACK time. A short row is a skipped frame. The [replay](replay.py) checks every opportunity, stream order, outstanding credits, skipped frames and the original summaries. The [manifest](results/SHA256SUMS) binds the archive. The application probe echoes metadata after checking the frame pattern. These records cannot locate buffering inside the OS, switch or radio.
