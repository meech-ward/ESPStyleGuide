# What counts as delivery over HaLow?

On two XIAO S3s the first UDP burst exposed an AP crash **after** the station had joined. The [AP fix](../README.md#why-the-ap-crashed) made it possible to test a reply, a complete stream and a restart. The examples let you run the transport code without a radio before adding the [hardware and driver](../README.md).

| Question | Evidence from the US bench |
| --- | --- |
| Did both boards see the same data? | [First burst](../results/link/fixed.txt) matched 20/20. [Eight bursts](../results/link/steady.txt) matched 160/160. The station measured a 22.553 ms median, 32.027 ms p95 and 162.545 ms maximum round trip. The first request was the slowest. |
| Can the station survive losing the AP? | [AP reset](../results/link/restart.txt) after reply 5 of burst 2. Across 80 attempts there were 13 failed sends, 3 sent without a reply and 64 matches. The first new match came 17.666 s after reset and 8.524 s after the AP printed `UDP READY`. The last burst returned 20/20. |
| Does a wrong passphrase work? | [Wrong key](../results/link/wrong.txt) produced no station link-up or exchange in 8 s. After resetting the station and supplying the right key, 40/40 matched. This only tests that window and retry procedure. |
| Can a transfer cross several socket reads? | [Five connections](../results/link/tcp.txt) delivered 1.25 MiB. [Twenty more](../results/link/tcp-long.txt) delivered 5 MiB. For those 20, median payload throughput was 0.720 Mbit/s, range 0.499–0.763, aggregate 0.706. |
| Does a partial write count? | In the [TCP interruption](../results/link/tcp-restart.txt), resetting the AP left the sender with 97,492 of 262,144 bytes accepted locally and error 113. The AP never acknowledged that run. Two **new** transfers succeeded without resetting the station. No attempt resumed partial data. |

We then rebuilt both roles from clean SDK trees and flashed the [final UDP images](../results/link/restore-images.json). [Twelve bursts](../results/link/restore.txt) matched 240/240. Median round trip was 23.421 ms and the 95th percentile was 32.342 ms. The [second AP reset](../results/link/restore-restart.txt) produced 13 failed sends, two losses and 65 matches. The first verified reply arrived 13.439 s after reset and 4.256 s after the AP reported ready. Both boards returned to the idle provisioning prompt.

The station measures UDP round trips with one monotonic clock, including the first request. The p95 uses nearest rank, the 152nd of 160 or 228th of 240. Recovery uses timestamps on one USB host in microseconds, including serial buffering and a deliberate eight-second hold before reprovisioning the AP. These interruptions illustrate behavior on nearby boards. Range and worst-case recovery remain unknown.

An [earlier capture](../results/link/incomplete.txt) reports 240 matches in its summaries but lacks one station reply. A [second incomplete capture](../results/link/missing-status.txt) lost a stack report and the old runner waited for an extra burst. The [live runner](pair.py) now stops on these gaps. The [replay](replay_pair.py) rejects both. We excluded both from the timing figures. From the workspace root, run `./Examples/HaLow/check.sh` to replay the evidence and test both transports without any devices.

## Choose the contract

For a small request, [probe::measure](probe.hpp) returns counts. Inspect `sent`, `matched`, `lost` and `errors` together. A timeout can leave `error` zero. When the response matters, decide whether to retry based on the operation. An echo is safe to repeat. An operation with side effects needs a stable identity and a decision about duplicate requests.

For bulk data, [stream::send](stream.hpp) opens one TCP connection per call on port 42223. Check `result.error` before using `result.bytes` as a delivered count. On failure the sender only knows what the local socket accepted. A missing acknowledgement can also mean the peer finished but the reply was lost.

- [The sender](stream.cpp) sends a 12-byte header with a marker, run ID and length in network byte order, then generates 256 KiB in 1 KiB blocks. The receiver checks every byte, including partial reads. It waits for EOF after the last byte before acknowledging the run and length. The sender checks the acknowledgement and EOF.
- One 30 s deadline covers connect or accept and all subsequent socket operations. Throughput uses `8 × payload bytes / station elapsed microseconds` in Mbit/s. The timer starts after connect and runs through acknowledgement and EOF. It excludes association, connection setup and the two-second pause between runs. Aggregate throughput divides total payload bits by the sum of timed intervals.
- [Host tests](test_stream.cpp) split writes, truncate, append or corrupt the body, stall the reader and return a stale or missing acknowledgement. The same exchange code runs on the S3. During the 20 connections the 8,192-byte main tasks had at least 5,672 bytes of unused stack on the AP and 5,656 on the station. The lowest post-transfer free internal heap samples were 298,772 and 306,268 bytes, respectively. These samples cannot establish peak memory use.

## Isolate UDP failures with loopback

The [local app](Local/main/local.cpp) runs the same UDP probe against lwIP on either ESP32-S3 without a radio or credentials. From the workspace root, use the host check first. The last two commands build separate USB Serial/JTAG images, one per flash size. No command here writes a device.

```sh
./Examples/HaLow/Link/check.sh
# Activate your ESP-IDF environment first.
Examples/HaLow/Link/Local/build.sh 8
Examples/HaLow/Link/Local/build.sh 16
```

Use [Bench](../../Bench/README.md) to verify the host, probe flash size and flash the corresponding `Local/.build/s3-8` or `Local/.build/s3-16` directory. The standard S3 uses profile `sense` and the Plus uses `plus`. Open the console before pressing reset and record from `LOCAL boot` through `LOCAL done`. Allow about ten seconds. The app runs three rounds and returns. A failed assertion prints its source line and errno before aborting. Keep the complete capture even for a failed run.

## What counts as a reply?

[measure](probe.hpp) uses a connected UDP socket, a fresh 32-bit run ID and a sequence number. A valid response must come from that peer, contain exactly the two network-order words sent and arrive before a single monotonic deadline. Reading nine bytes catches a long packet with a valid eight-byte prefix. Rejected packets cannot extend the deadline. A run ID distinguishes stale replies but provides no authentication.

A failed send increments `errors` without claiming a packet. Each complete send contributes to exactly one of `matched` or `lost`. A receive failure also increments `errors`. For a client that requires delivery, handle the full summary. A successful local send alone tells you nothing about the peer.

[The host and device test](test_probe.cpp) checks the following sequence on `127.0.0.1`.

| Case | Required observation |
| --- | --- |
| Bad address, zero count or zero deadline | Four rejected calls, each with `EINVAL` and zero sends. |
| Five requests with injected faults | Match 1, 3 and 4. Time out 2 and 5. Discard a wrong run, wrong sequences, empty, short, oversized and duplicate data. Eight rejects reach the application. The connected socket also excludes the other sender. |
| Wrong replies every 30 ms | One 150 ms budget expires while traffic continues. The later correct reply cannot count. |
| Echo server | Refuse a second bind, drop malformed requests, match three valid replies, close and rebind the port. |

We deliberately space malformed replies so the default six-slot lwIP UDP mailbox can drain. A receive queue overload needs its own test. The listener uses a worker thread with a 6,144-byte default stack. The 8,192-byte main task had 6,828 bytes of minimum free stack in all six rounds. That reading covers the main task alone. Timing includes instrumented USB logging.

[Standard S3](../results/sense-local.txt) and [Plus](../results/plus-local.txt) both completed three rounds. `../test_results.py` checks the archived traces with the exact observed counts and event order. The live host check tolerates different scheduling. These are local socket and restart tests. No packet crossed the air.

## Verify startup without association

The US test bench uses `link 8 US` on the standard S3 and `link 16 US` on the Plus. The SDK’s [US and Canadian channel tables](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/src/mmregdb/mmregdb.c#L116-L372) have 48 identical rows at these revisions. Their country tags differ. The [US](../results/us/images.json) and [Canadian](../results/images.json) builds have the same radio firmware and board file hashes.

1. Open USB Serial/JTAG and reset. Match the role and ELF at `LINK boot` and `WIFI READY`. Require a real firmware version and the exact selected country. The USB prompt follows a successful initialization and shutdown of the idle transceiver.
2. For the negative test, send 120 `Z` characters, then `JOIN x`, then the bytes `JOIN x\0\t` with a NUL and a tab. Terminate each with LF and wait for the next ready line before sending the next case. All three lines should be discarded.
3. Send the bytes `JOIN ` followed by a tab and LF. An empty name and key should end this boot with `LINK stopped enable=-1`. Reset and check two new ready prompts. [Station log](../results/us/sense-usb.txt) · [AP log](../results/us/plus-usb.txt).

## Pairing and recovery

Select a supported profile for the physical location. Confirm the module, antenna type and gain and installation conditions before enabling a transmitter. The [US grant](https://fccid.io/XMR2024FGH100MH) requires at least 20 cm from people. Check the [module instructions](https://device.report/m/f9b250f2790a50a865d4ab7e73995766a870eab1b869f3da6f6ce427f89ae046.pdf#page=44) for the installation and antenna limits.

[radio.c](radio.c) keeps the C SDK’s initialization and callbacks together. [link.cpp](link.cpp) handles startup, credentials and the worker loop. [probe.cpp](probe.cpp) owns the sockets and the reply contract. The local app compiles the last file unchanged without including the radio component. This division let us test deadlines and the real network stack while radio initialization was failing.

[Hardware scan](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/umac/scan/hw_scan.c#L228-L266) uses the channel table’s power entries directly. After the vendor’s idle boot, the adapter releases the idle interface and selects only channel 26 and its two 1 MHz subchannels, 25 and 27. It copies the three vendor entries into static storage, preserving the country and all stricter limits. Each entry is capped at 5 dBm and the normal driver override is also set. These are software requests. Radiated power has not been measured.

The [legacy link callback](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/include/mmwlan.h#L2822-L2841) operates in station mode only. The one-AP-per-boot adapter uses synchronous startup and reads the actual AP MAC before bringing up the network interface. An app that stops and restarts a role without resetting would need to handle VIF transitions.

### Run on the USB host

First [build](../README.md#rebuild-the-port) and check the board file in each image. Use the [bench tools](../../Bench/README.md#know-which-board-will-change) to map the two USB digests and flash the matching images. Use `plus` for the 16 MB AP and `sense` for the 8 MB station. Record the complete ELF digests from the verified flashes. Use the same transport on both boards.

The [runner](pair.py) executes on the Linux USB host with pyserial. It **resets both boards** and expects this US installation. Run it on the USB host directly or send it over SSH. From the build host, set the four variables to the two private board selectors and the two verified ELF values. The following command uses the UDP images.

```sh
ssh -T "$USB_HOST" "~/esp-bench/.venv/bin/python -Bu - steady 8 $PLUS_ID $AP_ELF $SENSE_ID $STA_ELF" \
    < Examples/HaLow/Link/pair.py > steady.txt
```

The runner waits for both firmware identities, idle startup and the selected channel and power settings. It sends a fresh network name and passphrase over USB for each exercise. No credentials enter the command line or the published log. The AP requests SAE, protected management frames and one client on channel 26, class 69. The isolated network uses static addresses `192.0.2.1` and `192.0.2.2`. Keep the echo and test data services off shared networks. Neither provides application authorization or rate limiting.

| Images | Runner arguments | Procedure |
| --- | --- | --- |
| Either | `idle 1` | Verify both idle boots without provisioning. |
| UDP | `short 1`, `steady 8` or `steady 12` | Match echoes and replies by run and sequence on port 42222. Each burst has 20 requests with a 750 ms deadline each and a 100 ms gap. |
| UDP | `wrong 2` | Hold a different station key for eight seconds, reset that board, then send the right key. |
| UDP | `restart 4` | Reset only the AP after the fifth reply in burst two. Wait eight seconds, then provision the AP again. |
| TCP | `tcp 5` or `tcp 20` | Open a fresh connection for each 256 KiB payload. |
| TCP | `tcp-restart 3` | Reset the AP three seconds after both sides report the first success. Reprovision after eight seconds. Require three complete transfers overall. |

After an exercise require `test idle` and `test done`. If the runner is interrupted, run `idle 1` and confirm both ready prompts. The runner reports capture completion. Replay checks delivery. Create an image record matching the [example](../results/link/images.json) using the actual ELF values, with `plus.role` set to `ap` and `sense.role` to `station`. Run the matching command for your capture.

```sh
python3 -B Examples/HaLow/Link/replay_pair.py steady.txt --case steady --rounds 8 --images images.json
python3 -B Examples/HaLow/Link/replay_tcp.py tcp.txt --rounds 5 --images tcp-images.json
python3 -B Examples/HaLow/Link/replay_tcp.py tcp-restart.txt --rounds 3 --restart --images tcp-images.json
```

The restart replays check the observed sequence on this hardware. The UDP replay expects a station down/up report before burst three. The TCP replay expects one partial send with Xtensa errno 113. Investigate any different sequence before treating it as the same result. A new valid capture may still include lost requests. Check the totals as well as the exit code.
