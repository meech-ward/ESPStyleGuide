# XIAO Sense measurements · 14 December 2026

[Capture and protocol](../README.md) · [Calculation](../replay.py)

**PASS means that the sender and the receiver agreed about delivery and loss.** It allows dropped blocks and superseded frames. Run `python3 -B Examples/SenseStream/replay.py` from the workspace root to recheck the wireless and loopback runs. The logs contain counts and timing only.

## Hardware and build

A standard 8 MB XIAO ESP32-S3 Sense with 8 MB octal PSRAM ran the OV2640 at 320×240 in color bar mode and PDM microphone at 16 kHz. The device transmitted only hardware color bars and generated 1 kHz tones. Its USB console and power ran through a powered hub on a Steam Deck. A separate ESP32-C6 supplied the local Wi-Fi access point. The Python receiver ran on a Raspberry Pi 3B using wlan0. The Sense connected after the `LOWPOWER` command requested a per-boot transmit power limit. This result does not isolate the cause of earlier association failures.

Firmware used ESP-IDF 6.1.1, esp32-camera 2.2.0, Espressif GCC 15.2.0, GNU C++26 and GNU C23 with `-Os`, exceptions and RTTI off, 160 MHz CPU and 80 MHz PSRAM. The wireless image measured 902,384 bytes. The measured ELF SHA-256 was `8829cc8eb2b7b1998ef17178b0fdedf44c43309a10469c58b1a1fa6e9d0450cc`.

After adding the loopback build option, a clean wireless build again produced 902,384 bytes, with ELF SHA-256 `8e40aaa54426e5d28f822388f1493b949148a294cbbd612220d77ea360eff0a5`. Comparing application images and disassembly showed only changed digest and check fields plus two error-report line numbers in `app_main`. Hardware measurements use the earlier wireless build.

## What happened when the reader paused

In the [three repeated runs](media-stall3.txt), both transports used a four-record credit window, a one-frame pending preview and four queued 20 ms audio blocks. The 2,000 ms test doubles capture time to allow recovery. Each row pools three runs. The last column gives the median delay from resuming grants to the Pi receiving a complete video packet, measured on the Pi alone.

| Transport | Pause | Delivered previews | Delivered tone blocks | First video after resume |
| --- | ---: | ---: | ---: | ---: |
| TCP | 500 ms | 84 / 120 | 234 / 300 | 18.3 ms |
| WebSocket | 500 ms | 83 / 120 | 214 / 300 | 32.7 ms |
| TCP | 2,000 ms | 90 / 240 | 308 / 600 | 23.4 ms |
| WebSocket | 2,000 ms | 91 / 240 | 302 / 600 | 28.8 ms |

In the [full suite](media-suite.txt), stopping socket reads for 500 ms with credits available produced a much longer maximum send time of 1.02 s on TCP and 1.44 s on WebSocket. The longest camera driver buffer holds in those two cases were 1.60 ms and 1.52 ms. The camera returned all 40 measured frames on each run. The Pi received 16 and 7 respectively. A protocol grant and available socket space answer different questions.

The full suite also withheld all audio credits until the producer stopped. Both transports delivered the first four blocks in sequence, with **96 missing at the end**. No later audio arrived to reveal the gap. The final producer count made it visible.

## Uninterrupted delivery

The [quick check](media-quick.txt) delivered all 40 frames and 100 tone blocks on both transports in combined mode. Later in the full suite after cancellation, WebSocket delivered 38 frames and 89 blocks, while TCP delivered 40 and 100. All four combined sessions reported zero DMA overruns. This prompted repeated runs rather than a transport ranking based on one sample.

In [five more runs per transport](media-both5.txt) both paths delivered 200 of 200 frames. TCP delivered 500 of 500 tone blocks. WebSocket delivered 496 of 500, with all four missing blocks in one run. These are short runs, one viewer, one link, one fixed scene and a two-message WebSocket framing choice. The test does not establish a general performance ranking. Keep the four slots as a stress-test value. A recorder needs a measured outage budget and a way to report gaps if that budget is exceeded.

Across all 52 completed wireless windows, excluding interrupted sessions and the idle takeover probes, the camera returned 2,160 of 2,160 measured buffers. The receiver accounted for 1,601 previews and the sender replaced 559. It delivered 3,404 tone blocks and counted 1,196 drops from 4,600 completed microphone blocks. No completed window reported a DMA overflow. The mix includes intentional stalls, so these totals cannot estimate normal loss rates.

Minimum reported stack headroom was 4,628 bytes for sending, 4,468 bytes for the camera task and 3,424 bytes for the microphone task. The lowest internal free heap watermark was 138,632 bytes. The largest free internal block reached a low of 108,544 bytes across end-of-session samples. These measurements only apply to the tested firmware and input.

## USB-triggered on-board loopback

The [local TCP](loop-tcp.txt) and [WebSocket suites](loop-ws.txt) use the same capture tasks on the same Sense with Wi-Fi off. The local viewer exposed an intermittent failure when a slow WebSocket reader filled the default TCP receive path. Increasing the loopback packet limit alone gave the same outcome. Increasing the local TCP receive mailbox from six to 16 messages let [ten identical trials](loop-slow.txt) finish. The [controls and reproduction steps](diagnostics/README.md) preserve the failures and the exact firmware identities. These runs are separate from the wireless totals above.

In [12 cancellation and restart pairs](loop-handoff.txt), the viewer dropped one connection during capture and requested a combined stream on the other transport. Six pairs ran in each direction. The six deliberate WebSocket disconnects produced HTTP server warnings. The interrupted sessions returned all 72 acquired frames. The following sessions delivered all 480 frames and 1,200 generated tone blocks, with zero DMA overruns. To repeat the sequence, alternate `WS CANCEL` followed by `BOTH` with `CANCEL` followed by `WS BOTH`. Wait for each command to finish.

### Cancellation at three points on the 8 MB Sense

In [12 cancellation and restart pairs](loop-startup.txt), the receiver closed immediately after BEGIN, during camera warmup or after 24 data records. Each point ran twice per protocol, with a full audio and video trial on the other protocol after every close. The USB loopback test checks sensor counts, pending queues, sends and local receipt separately. All measurements used camera test bars and synthetic audio.

The interval from closing the local socket to observing producer shutdown was 161.51–168.34 ms immediately after BEGIN, 45.10–50.02 ms during warmup and 39.67–61.17 ms after 24 records. The 12 restarts received 480 frames and 1,200 tone blocks. All cancellation and restart runs reported zero DMA overruns. An in-progress camera driver call can still delay shutdown. These timings apply to this board and loopback workload.

Recheck with `python3 -B Examples/SenseStream/replay.py --cancel Examples/SenseStream/results/loop-startup.txt`. App size 433,696 bytes. ELF SHA-256 `b10a3d5403713a5be20bf498c94ae28145aa4f18fee040f91ea20cb1b66517bc`.
