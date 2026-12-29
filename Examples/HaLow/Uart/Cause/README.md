# Which UART step failed?

**The peer can verify a reply while its sender still lacks a local acknowledgment.** In [run 3](results/cause3.txt) the station verified reply 4 and started request 5. The AP was still waiting for its own modem to acknowledge reply 4 when a frame arrived. The AP stopped with 264. The trace cannot identify that frame. Retrying a side effect on this evidence could apply it twice.

The [diagnostic patch](cause.patch) distinguishes parser errors, incomplete input, late events and unexpected status lines. It leaves the [original exchange](../main/exchange.cpp), deadlines and retry policy intact in the example. Existing logs already distinguish a missing modem prompt from an unexpected frame during a write. The new diagnostic line appears only on previously ambiguous failure paths. It records a fixed reason, stage, byte counts and an elapsed deadline overrun. No frame contents, radio addresses or credentials are logged.

## Twelve ordinary batches

On 20 December 2026 the two LILYGO T-Halow VER1 boards reported 908 MHz, 2 MHz bandwidth, automatic rate selection and 6 dBm. Each S3 ran the same image as its peer. Both Ethernet cables stayed connected to the isolated switch. No Ethernet test ran concurrently. We used the UART application with no deliberate drops or radio setting changes. Each batch aimed for 20 matching replies. The first six used the normal 40 ms turnaround. The next six used 120 ms in both directions.

| Initiator | 40 ms, verified replies | 120 ms, verified replies |
| --- | --- | --- |
| STA | [10, prompt](results/cause1.txt) | [9, prompt](results/slower1.txt) |
| AP | [20, complete](results/cause2.txt) | [13, frame](results/slower2.txt) |
| STA | [4, frame](results/cause3.txt) | [10, prompt](results/slower3.txt) |
| AP | [20, complete](results/cause4.txt) | [13, reply prompt](results/slower4.txt) |
| STA | [20, complete](results/cause5.txt) | [13, prompt](results/slower5.txt) |
| AP | [4, header](results/cause6.txt) | [10, reply prompt](results/slower6.txt) |

- **Prompt** means the station timed out before the first modem OK for its next request (stage 1, error 263). **Reply prompt** is the same stop while answering the AP. In both reply cases the AP logged its intent to retry. There is no evidence that the modem accepted a second attempt.
- **Frame** means the responder saw a binary frame while waiting for its second modem OK (stage 2, error 264). In both cases the initiator had verified the reply. The role reporting the error changed between trials.
- **Header** means the AP rejected a line containing `+RXDATA` while waiting for reply 5 (stage 0, error 264). The station had received both local acknowledgments for its echo. The AP still had 110 unread bytes in its input buffer. That count gives neither the frame length nor the cause of the malformed line.

The recorder stops at the first failed end. A fresh USB prompt confirms S3 cleanup only. Three of six ordinary batches finished at 40 ms with 78 verified replies in total. The 120 ms group verified 68 replies and completed no batches. The longer pause failed to resolve the problem. The sequential groups are too small to establish a rate or the cause of the [earlier station stops](../results/README.md#three-ordinary-failures-on-20-december). Keep the original timing and [retry only at a known boundary](../README.md#where-a-retry-is-safe).

## Reproduce

Run these commands here with Bash, Python 3, `patch` and a C++26 compiler. They use local files and simulated UART calls only.

```sh
./check.sh
SANITIZE=1 ./check.sh
python3 -B recorded.py
```

The [host check](check.sh) applies the patch in a temporary copy. It runs the [original simulation](../simulation/exchange_test.cpp) before and after instrumentation. [Eighteen probes](probe.cpp) check failure reasons, writes and virtual deadlines across all three variants. [Offline replay](recorded.py) verifies the patch and capture checksums, image digests, role order, each endpoint's sequence, replies, stop conditions and final USB prompts. A successful replay includes the nine failed batches.

For a hardware repeat, use a fresh copy of the [dedicated pair setup](../README.md#prepare-a-dedicated-pair) per build. From that copy's `Uart` directory run `patch -p0 -F0 < Cause/cause.patch`. For the second build only, change both turnarounds before compiling.

```sh
sed 's/pdMS_TO_TICKS(40)/pdMS_TO_TICKS(120)/g' main/exchange.cpp > main/slower.tmp
mv main/slower.tmp main/exchange.cpp
```

Use [ordinary trials](../README.md#run-and-verify) and alternate `--ping sta` and `--ping ap` three times per image. Preserve nonzero exits. Confirm command mode before starting another session after an uncertain write.

On ESP-IDF 6.1.1 with GCC 15.2.0, GNU C++26 and size optimization, the [40 ms](results/image.json) and [120 ms](results/slower-image.json) apps each occupied 173,776 bytes, 384 more than the [original](../results/image.json). The original firmware was restored after testing.
