# Camera and audio on two XIAO S3s

How much buffering would a listener need while a camera shares the same connection? This experiment sends ten seconds of media directly from the Sense to the Plus over Seeed HaLow. Neither computer handles media during a timed interval. Compare the [LILYGO bridge experiment](../Bridge/Media/README.md), where Linux supplies the codecs and the boards carry Ethernet traffic.

## What the receiver could play

[Watch two reconstructions with a 200 ms buffer](results/playout.mp4) or [play the complete 5 fps recording at nominal timing](results/bars.mp4). The colors come from the OV2640 test generator. The switching tone comes from the S3. The clock, status text, audio gain and timeline are added offline. The Plus has no speaker in this setup. The microphone ran separately and only sample counts left the device.

On the same US bench on 20 December 2026, two 5 fps recordings delivered 50 images and 500 audio blocks each. [Split writes](results/split.txt) met every 200 ms audio deadline. [Joined records](results/joined.txt) missed 268, leaving **5.36 seconds of silence**. The [reconstruction](playout.py) substitutes silence for each late block and holds the newest frame available and due for display. It showed 50 and 46 distinct frame numbers respectively. These are the first two successful timed recordings, with [one association timeout](results/join-timeout.txt) between them. Treat this as a demonstration of variability. A single run cannot rank write policies.

**Choose by what the listener can tolerate.** TCP fits a recording that can wait for missing bytes. For a live preview, give audio a deadline and discard stale video. The [UDP trials](#does-spacing-the-jpeg-fragments-help) show how much that can cost in lost blocks. Neither path guarantees smooth playback. The two recordings averaged about 5.4 kB per JPEG. At 5 fps with PCM that is about 472 kbit/s of payload. Test the expected scene and lighting before setting a rate. More detailed images can need more fragments or exceed the receiver slot.

Two passes at each rate on the [TCP images](results/images.json) gave the following results. Each cell counts late audio blocks out of 1,000 with the same 200 ms allowance. All 12 trials passed both ends' delivery checks.

| Station write policy | 2 fps | 5 fps | 10 fps |
| --- | ---: | ---: | ---: |
| [S · separate header and body](results/baseline.txt) | 655 | 27 | 0 |
| [F · fill 1,440 bytes before writing](results/batchrate.txt) | 186 | 169 | 43 |

- **Delivery can lag while individual gaps stay small.** [25 fps with F](results/overload.txt) delivered 250 JPEGs, 500 audio blocks and 1,667,001 payload bytes. The station took 18.663 s through the reply. The longest audio gap at the AP was 134 ms, yet 493 audio blocks were late. Playback fell 8.602 s behind. The camera supplied a fresh preview when requested, so even a recording at nominal timing can compress the time between actual exposures.
- **A lost connection can interrupt a borrow.** In the [AP reset](results/restart.txt), the station staged 177,531 bytes and reported error 113. It released all 16 borrowed frames, including the one interrupted during transfer. The host observed station link-up 12.426 s after the AP reset, including a deliberate hold of at least 8 seconds. A fresh run delivered 589,713 bytes. No station reset or partial transfer resume was needed.
- **Lower frame rates did not reliably reduce stalls.** The [initial sweep](results/initial/rates.txt) had a 2.10 s audio gap at 2 fps and a 103 ms maximum across two 10 fps trials. In an [early TCP_NODELAY test](results/initial/nodelay.txt) the 5 fps case took 21.096 s through the reply. The following 10 fps trial counted matching bytes and CRCs but failed to finish the acknowledgement. Keep this trace as a failure. The test does not isolate the root cause.
- **Validate the apparatus too.** [Three checks](results/sense-check.txt) using [SenseCheck](../../SenseCheck/README.md) returned 36/36 QVGA buffers and read 48,000 microphone samples without a timeout or clip. A [failed interruption test](results/initial/ready-race.txt) stopped after reprovisioning when a repeated ready prompt reached the runner. The corrected runner waits for the next prompt after the hold before resending credentials.

## Follow one block

1. The [Sense camera worker](capture.cpp) puts a QVGA JPEG into a single replaceable preview slot. The sensor must be an OV2640 with its internal color bars enabled. After startup frames are discarded, every published frame requires a register readback and JPEG boundary checks. The worker returns the driver buffer immediately after copying it into PSRAM. Three 16 KiB slots keep a writer, a pending frame and one outstanding borrow separate. Only descriptors move under the lock.
2. A separate PDM worker checks 16 kHz mono microphone activity, counts DMA overruns and clears its scratch buffer. No mic samples enter the stream. [The sender](stream.cpp) generates 320 signed little-endian PCM16 samples every 20 ms and changes between 500 and 1,000 Hz once per second. A known signal lets the receiver check every sample. It also keeps conversations out of recordings.
3. The sender puts a JPEG after the first audio block and every `50 / fps` blocks thereafter. It borrows a frame at most 250 ms old and waits up to 250 ms for one to become available. A scoped guard returns the slot even on a failed write. Camera driver waits stay on the producer task. Waiting for a fresh preview still affects audio. A stalled TCP send can still hold up both tracks.
4. The Plus checks the packet type, per-track sequence, length, running payload CRC32, PCM pattern and JPEG boundaries. It requires EOF before sending a reply. The Sense requires the matching run, length and checksum followed by EOF. A failed trial earns no delivery credit. A subsequent trial starts a new connection and a new run ID.
5. The [receiver](media.cpp) measures arrival gaps after validation. For block `i`, lateness is the elapsed time since the first verified audio block minus `i × 20 ms`. A 100 ms buffer would miss each block more than 100 ms late. This models an uninterrupted fixed playback clock, with no drift correction or concealment. It excludes the wait for the first block. Each endpoint uses its own clock. Never subtract sender time from receiver time.

### Where the bytes go

The service listens on TCP 42224 on the dedicated AP. Each header contains four big-endian 32-bit words. The start header has magic `AV01`, a random run ID, requested fps and 500 blocks. Every `AUD1` or `JPG1` header carries sequence, payload size and cumulative CRC over payloads only, starting at zero. The final `ACK1` carries run ID, total payload length and CRC. The 30 s deadline includes connect or accept. Each reported elapsed interval starts after connection and includes finishing that role's exchange.

The audio alone requires 256 kbit/s. For ten seconds, add the JPEG bytes and `16 × (500 + 10 × fps + 2)` bytes for the protocol, before TCP, IP and radio overhead. The application serializes audio and video onto one ordered stream. Its camera mailbox can discard old previews, but TCP cannot skip a large JPEG already ahead of the next audio block.

## When a late frame has no value

[The UDP path](udp.cpp) sends one PCM block every 20 ms and up to one 1,152-byte JPEG fragment immediately after it. It skips expired work. Only complete JPEGs that pass the frame CRC count. One 11,520-byte slot can accept reordering within a frame. A newer image evicts an incomplete one. The Plus returns its counts, gaps and late totals in a repeated report. A successful exchange means the sender received a summary. Always check loss and lateness separately.

The fixed clock starts with the first valid audio arrival adjusted by its sequence number. A missing block contributes to loss only. An audio block that arrives over 200 ms late contributes to lateness only. Video deadlines use the same clock and the JPEG completion time. Datagram headers include the run, sequence, fragment identity and CRC. This lab uses one known peer and one active stream. It does not implement a general media protocol.

On the [first UDP images](results/combined-images.json), six [consecutive trials](results/datagrams.txt) received 2,894/3,000 audio blocks and 276/300 complete images. Three received audio blocks were late. An [identical repeat](results/repeat.txt) received 2,988 and 298, with one late audio block. Both local skips and radio or stack loss contribute to missing data. Compare the station's `UDP SENT` with the receiver's `UDP END` before inferring where loss occurred.

### Does spacing the JPEG fragments help?

We ran eight 5 fps trials, then swapped U and V for each trial position. Each row covers 2,000 audio blocks and 200 JPEGs. Late counts are a subset of received counts. The [firmware pair](results/pacing-images.json) at `f7e015f` ran both schedules and a [two-run TCP check](results/final-tcp.txt).

| Order | Pacing | Audio received | Audio late | Images complete | Images late |
| --- | --- | ---: | ---: | ---: | ---: |
| [UVVUVUUV](results/pacing.txt) | U · consecutive | 1,906 | 1 | 183 | 0 |
| Same pass | V · spread | 1,938 | 1 | 187 | 4 |
| [VUUVUVVU](results/reverse.txt) | U · consecutive | 1,960 | 4 | 193 | 0 |
| Same pass | V · spread | 1,931 | 2 | 183 | 7 |

**Start with consecutive fragments here.** At 200 ms, U delivered 3,861 playable audio blocks and 376 timely images. V delivered 3,866 and 359. The small audio difference changed direction between passes. A five-fragment image finishes sending about 80 ms later with V, leaving less room for jitter. Loss includes local skips. U handed 3,994 audio blocks to the socket and V handed it 3,995. Across both passes the microphone task read 2,636,800 samples with zero reported DMA overruns.

Keep the [incomplete reverse pass](results/incomplete-udp.txt) out of these totals. At line 34 the station's summary runs into a camera report. Both boards reached idle. [The replay test](test_replay.py) rejects the whole capture and checks the replacement pass against the table.

### What changed after the comparison

With a new socket for every trial, an old packet can arrive before the new sender. A receiver that learns the run from that first packet can spend the whole trial waiting for the wrong sender. Both boards now start from a fresh boot and count the USB trial commands, starting at one. The AP checks the run before accepting a peer. This depends on one command per board per trial and fresh network credentials on each reset. Restart the pair after an error. For an independent client, negotiate a fresh session explicitly.

[Loopback](tests/udp/test_udp.py) delivers an old packet on a different socket first. It also withholds all summary packets. In that case the sender reports `UDP FAILED` and leaves delivery unknown. The [current images](results/session-images.json) completed [four more trials](results/guarded.txt) with 1,990 of 2,000 audio blocks and 197 of 200 complete images. One image was late. [Two 5 fps TCP runs](results/guarded-tcp.txt) delivered all 1,000 audio blocks and 100 images. The receiver missed 61 and 184 audio deadlines at 200 ms. These trials check the revised protocol and stay separate from the comparison.

| [Current build](results/session-images.json) | Application bytes | Static data bytes | Minimum media task stack remaining in the four UDP trials |
| --- | ---: | ---: | ---: |
| Sense · station | 1,274,144 | 51,408 | 4,780 B |
| Plus · AP | 1,366,576 | 58,880 | 3,772 B |

Static data sums DIRAM `.data`, `.bss` and `.noinit`. It excludes dynamic allocations. The new trial check and failure reporting together added 160 and 192 application bytes respectively. Static totals were unchanged.

## Run on the dedicated pair

Use [the pinned vendor SDK, module data and board checks](../README.md#rebuild-the-port). These commands assume the US installation and both matched HaLow antennas attached before power. Leave the SD slot empty. The 8 MB Sense has the camera and mic. The 16 MB Plus needs just the HaLow carrier. Both need octal PSRAM. Use fresh IDF shells from the workspace root.

```sh
# Activate your ESP-IDF environment first.
Examples/HaLow/build.sh link 8 US media
Examples/HaLow/build.sh link 16 US media
```

Each build prints a fresh scratch directory. Use its `halow/examples/link/build` directory with [Bench](../../Bench/README.md). Verify flash capacity and the US BCF for both images, flash only the corresponding USB selectors and use the full verified ELF digests. On the Linux USB host with pyserial, keep the two directories `Link/pair.py` and `Media/exercise.py` under the same parent. From that parent, choose one exercise at a time.

```sh
python3 -Bu Media/exercise.py "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" 2 5 10 > rates.txt
python3 -Bu Media/exercise.py "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" 5 --dump bars.bin > bars.txt
python3 -Bu Media/exercise.py "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" 5 5 5 --writes F --restart > restart.txt
python3 -Bu Media/exercise.py "$PLUS_ID" "$AP_ELF" "$SENSE_ID" "$STA_ELF" --udp UVVUVUUV > pacing.txt
```

The [exercise](exercise.py) resets and verifies both boards, provisions fresh in-memory credentials, drives each trial over USB and resets both to the unprovisioned prompt on exit. On a lost host connection, reset both boards and check both prompts. The listener accepts `L` for measurements or `R` to record one trial. The station accepts `1`, `2`, `5`, `A` and `B` for 1, 2, 5, 10 and 25 fps. The restart case resets the Plus three seconds into the second trial and withholds reprovisioning for at least eight seconds.

Choose TCP writes with `--writes S` (default), `N` (S with TCP_NODELAY), `J` (flush at each record boundary or 1,440 bytes) or `F` (fill 1,440 bytes across records and flush the remainder at the end). The 1,440-byte size matches this build's lwIP MSS. A write never guarantees TCP segment boundaries. A failed F trial can include staged bytes that never reached a socket.

With `--udp`, each letter specifies one ten-second trial at 5 fps. `U` uses consecutive audio slots for video fragments. `V` spaces them across the ten available slots. For a five-fragment JPEG that moves the last fragment from 80 ms to 160 ms after the start of the frame. This leaves less time for final delivery. Neither mode retries old audio or video. The UDP listener uses port 42225 and the TCP recording option is disabled.

Recording reserves 4,418,250 bytes of PSRAM plus 3,000 bytes for arrival times on the Plus for one trial, enough for 250 maximum-sized JPEGs and 500 audio blocks including three-byte record headers. With recording disabled the receiver uses one 16 KiB payload slot. The optional USB dump follows the application acknowledgement and consists of one byte (`A` or `V`), a big-endian 16-bit length and payload per record. Keep dumps private until the offline check has verified the actual pattern.

```sh
python3 -B Media/replay.py pacing.txt --udp UVVUVUUV --images images.json
python3 -B Media/replay.py bars.txt 5 --dump --images images.json --trace bars.json
python3 -B Media/clip.py bars.bin bars.mp4 --fps 5 --crc "$AP_CRC"
```

Supply your own matching [image identities](results/session-images.json) in the same format, and take the decimal CRC from the AP's `MEDIA END` row after verifying the transcript. [clip.py](clip.py) checks all PCM, CRC, frame dimensions and decoded test bars before rendering. Use Pillow 10.1+ and FFmpeg with libx264 and AAC. Playback uses nominal timing and adds the dashboard offline. The clip cannot reveal receiver stalls. Read the timing data alongside it.

Only use the isolated pair with test data. The application has no peer authorization or stream encryption of its own. A checksum is a consistency check. Before using private media, revisit device identity, access control, storage and the [dedicated security review](../../../Research/README.md#dedicated-security-review).


## Check without devices

Run `./Examples/HaLow/Media/check.sh` from the workspace root. It compiles the actual transport roles against loopback, exercises a simulated camera and microphone, replays the saved board logs and rejects edits. Pillow enables the optional JPEG and waveform checks. The [USB runner](exercise.py) ends with `test done` after the devices return to idle. Use [replay.py](replay.py) as the second check before using any result. The [TCP-only images](results/images.json) were built at revision `c6a7ab5`, before adding UDP. The first recordings in [initial](results/initial/) and aborted captures predate the complete timing protocol. Treat them as historical observations. The current replay checks the successful timed runs.

Recreate the comparison movie from both validated captures, from the `Examples/HaLow` directory. Use a fresh destination. The receiver measured arrival times in microseconds. A frame arriving exactly at the deadline counts as on time.

```sh
out=$(mktemp -d)
for name in split joined; do
    policy=S
    if [ "$name" = joined ]; then policy=J; fi
    gzip -dc "Media/results/$name.bin.gz" > "$out/$name.bin"
    python3 -B Media/replay.py "Media/results/$name.txt" 5 --dump --writes "$policy" \
        --images Media/results/images.json --trace "$out/$name.json"
done
python3 -B Media/playout.py "$out/split.json" "$out/split.bin" \
    "$out/joined.json" "$out/joined.bin" "$out/compare.mp4"
```
