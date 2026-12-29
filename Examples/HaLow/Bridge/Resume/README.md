# Resume a TCP upload after the radio disappears

**The receiver had one more block than the sender could confirm.** When we withdrew the LILYGO access point, the sender had offered 196,608 bytes and received acknowledgments for 131,072. On a fresh connection the receiver reported 196,608 verified bytes. The sender continued there. The receiver reread the entire 4 MiB temporary file and checked every byte.

This [C++26 example](resume.cpp) puts the application on Linux at both ends of the [isolated HaLow Ethernet bridge](../README.md#physical-switch-layout). The [ESP32-S3s](../../Uart/results/image.json) handle USB radio control. No camera, private file, cloud account or MCU file system is involved.

## Decide what survives

One job has a nonzero 32-bit ID, fixed length, one sender and one temporary file. Each socket lives for one attempt. A new connection starts with the same job ID. The destination and the sender's last confirmed and offered offsets outlive the socket. Offsets count bytes starting at zero and always point to the **next** byte.

1. Send `START(id, size)`. The receiver validates both values and returns `CHECKPOINT(id, offset)`.
2. With a single block in flight, the only valid checkpoint is the last confirmed offset or the end of the last complete block offered. A rewind, partial advance, jump or changed identity fails the job. A fresh job starts at zero.
3. Send `DATA(id, offset)` followed by exactly 65,536 deterministic bytes. The receiver checks the offset, reads a full block, compares every byte with the pattern for that ID and position, then writes at the expected offset. A short read leaves the offset unchanged. A storage error ends the job.
4. Return `ACK(id, next)` only after the write succeeds. Before acknowledging the final block, check the exact file length and reread all bytes. If the ACK disappears, the receiver can return that same offset in the next checkpoint, even at EOF.
5. Send `FINISH(id, size)`. Require successful completion at **both** processes. A missing finish can leave the sender successful and the receiver waiting. The runner rejects that outcome.

Every header is three big-endian 32-bit words for kind, ID and value. The five kinds above are numbered 1 through 5. Each role reuses a 64 KiB block on its host stack. The receiver stores 4 MiB in an anonymous temporary file. Choose the block size again for a microcontroller and measure its stack and storage latency.

Each connect, handshake, block exchange and finish gets at most three seconds of socket time, capped by a 75 s job deadline. Short reads and writes share the original deadline. A transient connection failure closes the socket. The sender waits 250 ms before retrying. The deadline cannot interrupt a blocked file operation. The runner also bounds the child processes.

## Run locally

From this directory with a C++26 compiler, Python 3 and Bash, run the following commands.

```sh
./check.sh
SANITIZE=1 ./check.sh
python3 -B recorded.py
```

The optimized and AddressSanitizer/UndefinedBehaviorSanitizer checks passed on macOS with Apple Clang 21.0.0. The optimized checks also passed on Linux ARM64 with Alpine GCC 15.2.0 in a local loopback-only container.

The [host checks](test.py) exercise both C++ roles on loopback. Independent peers change the transfer ID, size, data offset and payload. One acknowledges a block, reads another, disconnects and advertises a rewind, unaligned checkpoint, unoffered advance or different ID. The tests also remove every row in turn from each loopback capture. [Recorded checks](recorded.py) verify the archived checksums, both application streams, radio profile, control sequence and coordinator timeline without opening a socket.

## Run on the bridge

Use only the [dedicated isolated pair](../README.md#exercise-the-isolated-bridge). The transfer ID correlates a job. It offers no authentication or confidentiality. Build a native Linux binary and use process IDs from two prepared network namespaces. The first has 192.0.2.1 and listens on TCP 42226. The second sends from 192.0.2.2. Keep the route fixed with no other path. The runner enters those network namespaces only.

```sh
./check.sh
python3 -B run.py "$AP_PID" "$STA_PID" clean > clean.txt
python3 -B run.py "$AP_PID" "$STA_PID" loss > loss.txt
python3 -B replay.py loss loss.txt
```

The `loss` run closes the sender halfway through the block starting at 1 MiB. The receiver deliberately closes without replying after writing 2 MiB and after verifying 4 MiB. Expect three retries on each side, with checkpoints at 1, 2 and 4 MiB.

For a physical interruption, follow the [USB procedure](../README.md#interrupt-a-transfer) using `--interrupt --lead 4 --seconds 8`. This changes the AP role twice. Save the USB log separately and run the following probe on the network host when the coordinator reports `traffic begin`.

```sh
python3 -B run.py "$AP_PID" "$STA_PID" outage > outage.txt
python3 -B replay.py outage outage.txt
```

The `outage` profile injects no application failures. It requires a real reconnect at an intermediate offset. The [replay](replay.py) compares sessions in order and rejects ambiguous logs where the receiver logged an open but its checkpoint never reached the sender. Each capture contains both ordered streams, receiver first. Their row order across processes carries no timing information. Preserve stderr and exit status separately.

## What happened on 20 December 2026

One run per case on the [US bench](../results/physical/README.md) with the station sending. Times span each process's work, including retries. Retry counts include attempts that failed before a checkpoint. They do not measure packet losses.

| Capture | Sender time | Receiver time | Retries TX / RX | Checkpoints after reconnect |
| --- | ---: | ---: | ---: | --- |
| [Clean](results/clean.txt) | 7.432942 s | 7.438646 s | 0 / 0 | None |
| [Half block and two omitted ACKs](results/loss.txt) | 8.256077 s | 8.261761 s | 3 / 3 | 1, 2, 4 MiB |
| [AP withdrawn](results/outage.txt) | 22.911093 s | 22.916253 s | 4 / 1 | 192 KiB |

The [USB record](results/outage-usb.txt) shows two disconnected observations, a timed hold of 9.666088 s and reassociation at 908 MHz. This interval includes relay work. It excludes the time needed to withdraw and restore the AP. The [coordinator](results/outage-events.txt) saw both jobs finish successfully. Each transfer verified 4,194,304 bytes. One trial per condition cannot establish a typical recovery time.

The physical Linux x86-64 executable used Alpine GCC 15.2 and the command below. Its SHA-256 was `ffb1bcf35e86cd86af46460c29f0085c315560f5ea8094622992009c5d26f3ca`. The source SHA-256 was `041484faa454cf98959bfae75a50bfd46969b399e7b1e42105c59bb4b8e7235a`.

```sh
mkdir -p .build
g++ -static -std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -pthread resume.cpp -o .build/resume
```

**Scope.** The checkpoint survives reconnects while both processes remain alive. There is no durable checkpoint, atomic publication, power-loss recovery or multi-writer coordination. The deterministic pattern makes exact verification possible in this fixture. Real files need a stable content identity and an independent integrity check. A product that must survive reboot also needs a durable commit rule before acknowledging progress.
