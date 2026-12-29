# What does a HaLow stream look and sound like?

[Watch the 1.6 Mbit/s recording](results/halow.mp4) · [Watch the 7.2 Mbit/s overload](results/overload.mp4)

The beacon pulses every 15 frames in time with the music. Watch the frame counter, especially when the image breaks up. Both clips come from a **real radio crossing** on the [isolated LILYGO Ethernet pair](../README.md#physical-switch-layout). Linux paced a pre-encoded 12-second H.264/AAC program in real time. The other endpoint recorded the packets for offline decoding. We used an [original animation and soundtrack](source.py) so the experiment collects no camera or room audio.

- **Clean.** The receiver read all 1,827 datagrams. We copied the received streams into MP4 with no re-encoding. All 360 frames at 960 × 540, 30 fps and both channels of 48 kHz audio decoded. Separate SHA-256 checks of the decoded video and PCM matched the sender.
- **Overload.** The receiver missed 2,249 of 8,213 datagrams. FFprobe 9.1 counted only 166 decoded video frames and 389 decoded AAC frames, down from 360 and 564. The [playable rendering](conceal.sh) uses FFmpeg's error concealment, holds frames and pads audio gaps. We reduced the volume and limited peaks. Other players can react differently to the same damage.

## How much margin did the stream have?

One pass per rate on 20 December 2026. The same host used two network namespaces and one monotonic clock. Traffic ran from VLAN 102 to 101 via the physical radio pair. The LILYGO USB ports provided power and access to the S3s. The TX-AH radios handled Ethernet. These measurements exclude capture, encoding, decoder buffering and screen latency.

| MPEG-TS Mbit/s | Received / sent | Arrival p95 | Worst arrival | Arrived over 80 ms late | Unreceived |
| --- | ---: | ---: | ---: | ---: | ---: |
| [0.6](results/radio-600.json) | 688 / 688 | 4.5 ms | 8.7 ms | 0 | 0 |
| [1.6](results/radio-1600.json) | 1,827 / 1,827 | 5.4 ms | 27.6 ms | 0 | 0 |
| [3.2](results/radio-3200.json) | 3,653 / 3,653 | 40.6 ms | 91.2 ms | 15 | 0 |
| [5.2](results/radio-5200.json) | 5,931 / 5,932 | 142.4 ms | 154.2 ms | 2,823 | 1 |
| [7.2](results/radio-7200.json) | 5,964 / 8,213 | 154.9 ms | 178.1 ms | 5,849 | 2,249 |

Each arrival is measured from its nominal send slot to the receiver's socket read. Times include scheduling jitter. p95 uses nearest rank over distinct arrivals. Missing and late are disjoint. Network overhead is additional to the listed constant transport rate, which includes multiplexing and null padding. At 5.2 Mbit/s the missing datagram at zero-based position 5,406 contained seven null packets. Replacing that hole with null packets restored identical bytes. A successful file comparison would have missed the loss.

For a first trial on this short link, 1.6 Mbit/s left useful margin. Check again at the intended distance, with realistic motion and competing traffic. The [mixed workload](../Video/README.md) measures how waiting behind video affects a command. The [S3 Sense example](../../../SenseStream/README.md) uses JPEG and PCM on another transport. This experiment makes no claim that an S3 can encode the clip or that other radios deliver the same rate.

## Repeat locally

Use Python 3.10+, NumPy, Pillow and FFmpeg with libx264 and AAC to generate a new source. Font availability, encoders and versions can change the bytes. The offline checks need Python only and also decode the archived MP4s if FFmpeg is installed. Run inside this directory.

```sh
./check.sh
mkdir -p .build
python3 -B source.py .build/source.mp4
./encode.sh .build/source.mp4 1600 > .build/program.ts
python3 -B run.py --loopback --kbps 1600 < .build/program.ts > .build/local.capture
python3 -B replay.py .build/local.capture --extract .build/local.ts > .build/local.json
python3 -B replay.py .build/local.json
```

## Repeat across the radios

Use [the verified isolated trunk](../README.md#physical-switch-layout) only. Keep the two RJ45 cables on separate segments. Run one trial at a time. Use the same rate in the encoder and sender. Available values in kbit/s are 600, 1600, 3200, 5200 and 7200.

```sh
../tagged.sh "$TRUNK" 101 102 media --kbps 1600 < .build/program.ts > .build/link.capture
python3 -B replay.py .build/link.capture --extract .build/link.ts > .build/link.json
python3 -B replay.py .build/link.json
cmp .build/program.ts .build/link.ts
ffmpeg -v error -xerror -i .build/link.ts -c copy -bsf:a aac_adtstoasc -movflags +faststart .build/clean.mp4
```

A capture contains one newline-terminated JSON record followed by the received transport stream in packet order. Each datagram carries an RTP header and up to seven 188-byte transport packets. The receiver accepts reordered packets, keeps the first copy and fills gaps with null transport packets. This host fixture stores the short program in memory. It does no application retries. Use a new output name for each extraction.

To model a hard 80 ms network budget, add `--budget-ms 80` to extraction. That makes a separate file with late datagrams replaced by null packets. The trace always scores the original arrivals. For damaged input, inspect the decoding errors and use `./conceal.sh .build/link.ts .build/damaged.mp4` to see how much can play. Both archived videos used all received packets, with no extra deadline filter.
