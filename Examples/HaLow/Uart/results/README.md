# What the two radios delivered

**The pair completed 10 of 11 batches on 15 December 2026 and none of three ordinary batches on 20 December.** Each batch aimed for 20 verified round trips. The first session included deliberate faults and rejoin tests. In the second, the station stopped with `ESP_ERR_INVALID_RESPONSE` (264) in both roles. A successful association alone tells the caller little about the next exchange.

Both sessions used the same two 16 MB ESP32-S3 LILYGO T-Halow VER1 boards and [image](image.json) on the US bench. Each TX-AH reported `v1.6.4.3-28977`, 2 MHz, WPA-PSK and 6 dBm. Both had antennas and USB data cables. Ethernet stayed unplugged. These runs establish neither range nor a delivery guarantee.

## Three ordinary failures on 20 December

Both radios were in station mode when checked that evening. [Resuming the saved network](2026-12-20/resume.txt) restored the AP role. The setup log records both profiles, association on 908 MHz and return to the USB prompts. It contains no application exchange. Each subsequent run confirmed the same image, 908 MHz and automatic rate selection before starting. All three ran with fault injection off and logged no retries.

| Capture in order | Initiator | Verified replies | Last observations |
| --- | --- | ---: | --- |
| [Station sends](2026-12-20/station.txt) | STA | 12 | The AP received and locally echoed 13 (64 bytes). The station stopped before verifying a matching reply. |
| [Fresh run](2026-12-20/repeat.txt) | STA | 19 | The AP received and locally echoed 20 (128 bytes). The station stopped on that final request. |
| [Roles reversed](2026-12-20/reverse.txt) | AP | 12 | The AP verified reply 12 (48 bytes) and logged local acceptance of request 13. The station reported `wait stage=2 error=264` for its reply to 12. |

The [firmware](../main/exchange.cpp) prints `echoed` after the modem acknowledges the payload. The first two runs show that even both local acknowledgements can leave the initiator without a verified reply. The reverse run shows the other direction of uncertainty. **The peer verified the reply even though its sender could not confirm the local write.** Repeating a side effect on the strength of a local error would be unsafe.

The [recorder](../trial.py) stops collecting both consoles at the first failed end and resets both S3s. Both USB prompts returned each time. There is no `pair idle` success marker or terminal result from the AP. We cannot establish what happened to request 13 in the reverse run. Error 264 alone cannot distinguish malformed input, an unfinished frame at expiry or a late decode. These logs do not show the explicit modem `ERROR` from 15 December or establish the cause of the change between sessions.

## Current image

**15 December.** Eight of the first nine finished, followed by two successful batches after the interruption tests described below. [Reproduce the experiment](../README.md#run-and-verify) with the [verified image details](image.json). Each run uses a new identifier and cycles through 24, 48, 64, 96 and 128 bytes four times. A fault run deliberately skips replies 7 and 20 after advancing the receiver and injects an old reply at 11. Each side checks the entire frame. All nine used automatic rate selection.

| Capture in order | Initiator | MHz | Replies | Retried sequences | Median successful attempt |
| --- | --- | ---: | ---: | --- | ---: |
| [Ordinary](paced-ap.txt) | AP | 908 | 20 | 20 | 100.15 ms |
| [Ordinary](paced-sta.txt) | STA | 908 | 20 | None | 100.15 ms |
| [Faults](paced-reverse.txt) | AP | 908 | 20 | 7, 20 | 105.14 ms |
| [Faults](paced-loss.txt) | STA | 908 | 20 | 7, 20 | 100.15 ms |
| [Ordinary](paced-last.txt) | AP | 908 | 20 | None | 100.15 ms |
| [Rejoin and faults](paced-final.txt) | STA | 916 | 10 | 7 | Incomplete |
| [Fresh session with faults](recover.txt) | STA | 916 | 20 | 7, 20 | 100.15 ms |
| [Second rejoin and faults](reconnect.txt) | AP | 924 | 20 | 7, 20 | 100.15 ms |
| [Ordinary](confirm.txt) | STA | 924 | 20 | 11, 12 | 100.15 ms |

Time starts just before sending the command to the radio. The medians include the successful attempt only. A retry also costs the expired one-second attempt and a nominal 170 ms pause. On the [first run](paced-ap.txt), the last reply took 120 ms on the second attempt, so the caller waited roughly 1.29 s in total. The receiver logged just one valid request for 20. We cannot tell which transmission reached it.

- The [failed trial](paced-final.txt) had already reconnected and delivered ten replies. `unexpected stage=2 frame=0` means the radio returned an explicit `ERROR` following the binary write for 11. The S3 returned `ESP_ERR_INVALID_RESPONSE` (264) and stopped. Both S3s returned to USB prompts. Starting a fresh run after querying both radios worked. That does not determine the fate of the failed write.
- In the [last trial](confirm.txt) the AP rejected a 24-byte frame while expecting 11. The log cannot identify which bytes differed. The station retried 11 and 12 and got both replies. Replay this trace with `--ignored-request 11`. Ordinary replays reject an unexpected ignored frame.
- Both rejoin tests changed the AP into a station, checked twice that both radios were disconnected with a two-second hold between checks, then restored the AP and verified the new association before starting the application.

**Cost on ESP-IDF 6.1.1** with GCC 15.2.0, GNU C++26, size optimization, exceptions and RTTI disabled. The app occupied 173,392 bytes, the bootloader 18,880 bytes. Of the 6,144-byte main task stack, at least 4,092 bytes remained at the reported watermarks in completed runs and 3,884 on the failing sender. Minimum free internal 8-bit heap was 384,808 bytes. The readings precede the final log and exclude the radio's own resources.

## Cut the AP with a request outstanding

The [USB host](../cut.py) verified all 24 bytes at the access point, withheld the reply and changed the AP to station mode. Times are host observations from the start command. The offline timestamp records the readback of the new role and disconnected state. The stop time includes USB latency. We checked the other radio separately after the sender stopped.

| Capture | Received | AP offline by | Sender stopped | Rejoined |
| --- | ---: | ---: | ---: | ---: |
| [First complete cut](cut2.txt) | 26.4 ms | 813.2 ms | 1,012.4 ms | 924 MHz |
| [Repeat](cut3.txt) | 27.3 ms | 813.4 ms | 1,012.3 ms | 908 MHz |
| [Instrumented repeat](diagnostic/reason.txt) | 25.3 ms | 811.3 ms | 1,012.0 ms | 908 MHz |

All three stopped with 264 and no retry. The [first recorder](cut1.txt) incorrectly expected a retry, so its incomplete observation is excluded. On the instrumented repeat, the [diagnostic patch](diagnostic/reason.patch) reported `partial=1` at the deadline. The decoder had started a line or frame and had no complete boundary for another transaction. This establishes what the decoder saw in that run. It cannot identify the missing bytes or establish that the earlier stops had the same cause. Apply this patch directly to a fresh copy of the current sources for the [diagnostic image](diagnostic/image.json). Replay it with `diagnostic` and `--image results/diagnostic/image.json --mcs 255`.

The [fresh session after the first two cuts](after-cut.txt) got 20/20 replies. For 15, the receiver logged a request, a local echo, a duplicate and a second echo. The sender accepted the matching reply on its second attempt. This unforced retry exercised the change described below. The host started a new run after reconnecting. No interrupted operation resumed automatically.

Finally, we restored the original image on both S3s, verified both digests and ran the [reverse direction with forced drops](restored.txt). All 20 replies arrived, including retries of 7 and 20. Both S3s returned to the USB prompt. The last association check reported 908 MHz.

## How a successful fault test hid a bug

The [first simulated loss on hardware](first/partial-faults.txt) passed. The receiver deliberately omitted a response **before** advancing. A [real missed reply](first/missed.txt) at sequence 15 exposed the mistake. The receiver had sent a reply and moved to 16, so it ignored the repeat of 15. The sender timed out (263).

We changed the receiver to recognize the last completed request, regenerate its reply and stay available through a retry of 20. The [corrected drop test](large/loss.txt) passed. The other seven 20-message trials with frames up to 512 bytes timed out, including [two](large/station.txt) [station runs](large/station2.txt), [reverse direction](large/down.txt), [rejoin](large/outage.txt), [two](large/lower.txt) [fixed-rate trials](large/lower2.txt) and [automatic rate restored](large/back.txt).

## Is there a safe size?

The [one-way relay sweep](../sweep.py) used fresh random data and no retries. Each cell counts matches out of 20, ten each way, within 500 ms of local acceptance. Each size includes the 14-byte header. A miss may occur anywhere on the end-to-end path, including the serial link and the observer.

| Capture | MHz | Rate | 24 | 64 | 128 | 256 | 480 | 512 | Total |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [First complete](large/auto.txt) | 924 | Auto | 20 | 20 | 20 | 18 | 19 | 19 | 116/120 |
| [Fixed](large/slow.txt) | 924 | MCS 0 | 20 | 20 | 20 | 20 | 16 | 18 | 114/120 |
| [Restored](large/auto2.txt) | 924 | Auto | 20 | 20 | 20 | 17 | 18 | 17 | 112/120 |
| [After moving apart](short/apart.txt) | 908 | Auto | 20 | 19 | 20 | 18 | 20 | 18 | 115/120 |

The first three sweeps matched 180/180 through 128 bytes and 162/180 above it. We capped the example at 128. The fourth sweep used another image and channel and missed a 64-byte frame. The cap is a starting point. Three more sweeps ended early [near the end](large/sweep.txt), [at 512 bytes](short/bench908.txt) and [at 24 bytes](short/apart2.txt). We exclude them from the complete sweep totals.

**Moving the boards apart** left some misses. A separate 908 MHz relay check matched [185/192 before](short/near.log) and [188/192 after](short/farther.log). Each of 16 cycles sent 64, 96, 127, 128, 129 and 144 bytes in both directions, with a 480 ms receive budget and 40 ms pause. `AB` means AP to station. Alternating cycles used a fixed or random run ID with sequence 15. The fixed ID can match a late repeat. These diagnostic logs have no per-image digest. The distance was unmeasured and two samples cannot establish a cause.

Before adding the responder delay and retry pause, the smaller firmware completed five of nine trials before the reported move and two of four after. See the [rejoin](short/revisit.txt) and [two missing replies to 9](short/apart-loss.txt). Successful runs had medians near 60 ms. The current delay adds about 40 ms per successful attempt. The different channels and small sample sizes rule out claiming an optimal delay.

## Audit offline

Run `./Examples/HaLow/Uart/check.sh` at the workspace root. The [tests](../test_runs.py) check the three 20 December stops as failures and reject each as a completed run. They also check that individual missing or repeated rows and inserted resets fail replay. The [manifest](SHA256SUMS) covers the logs, profiles and patches. Use a scratch copy of the example to reconstruct earlier sources with `patch -p0` in order.

1. [Remove the new delays and diagnostics](short/profile.patch) for the [short image](short/image.json).
2. [Restore large frames](large/profile.patch) for the [large image](large/image.json).
3. [Restore the original receiver bug](first/missed.patch) for the [first image](first/image.json).

The per-console order is meaningful. The order of lines from different USB ports can change with scheduling. No network name, keys or hardware addresses are needed for replay.
