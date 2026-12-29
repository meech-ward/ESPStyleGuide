# Streaming with a slow viewer

Can the same two capture tasks keep going while a viewer stops reading? This XIAO ESP32-S3 Sense example compares framed TCP with binary WebSockets. Both use the same producers, queues, credit protocol and Python receiver. Camera previews favor the latest image. The audio test accounts for gaps, including loss at the very end.

[Hardware measurements](results/README.md) · [Offline replay](replay.py)

## Start here

Use the 8 MB Sense with its OV2640 and PDM microphone fitted, SD slot empty, and an antenna appropriate for the board. Verify [local capture](../SenseCheck/README.md) first. Use an isolated bench network. This test server has one active viewer and no client authentication or encryption.

1. From the [repository root](../../README.md#run-the-checks), activate the SDK and run `./check.sh latest`, then `./Examples/SenseStream/build.sh`. The build checks the toolchain and flags. It makes no board changes.
2. Identify the physical 8 MB Sense by USB identity, target and flash size. Flash the build in `Examples/SenseStream/.build/esp32s3/` using its generated flash arguments. Do not select the 16 MB Plus.
3. Use the [shared USB provisioning component](../components/bench_wifi/include/bench_wifi.h) on the primary Serial/JTAG console. Provide the network privately after `WIFI READY`. Match the firmware identity and wait for the assigned IP and `STREAM port=8123 ws=8124`. No credentials belong in the firmware image or logs. To reproduce the measured radio setup, send `LOWPOWER` over USB once the station starts. Check for `WIFI lowpower=ESP_OK`. This diagnostic transmit power cap lasts until reboot.
4. Run the receiver from a host on the bench network. It needs only Python 3 and the single [verify.py](verify.py) file. Set `SENSE_IP` to the assigned address.

```sh
python3 -u verify.py "$SENSE_IP" audio video both
python3 -u verify.py "$SENSE_IP" --transport both
python3 -u verify.py "$SENSE_IP" four pause long --transport both --repeat 3
```

Run `python3 -B Examples/SenseStream/test_verify.py` from the workspace root for the offline framing, bad-input and sequence checks. They require no ESP or Wi-Fi. The Python receiver retains just packet metadata for the current run. It never writes, renders or plays media.

## Run on a Sense without Wi-Fi

Use `./Examples/SenseStream/build.sh loopback` for the alternate image in `Examples/SenseStream/.build/loopback/`. Flash only that image's own arguments. The build enables the normal lwIP loopback interface. It launches the same producers, socket servers, ownership and credit handling as the wireless build. The [local client](main/loopback.cpp) connects over 127.0.0.1 and consumes one additional 64 KiB PSRAM buffer. No Wi-Fi provisioning or external receiver participates. [Loopback defaults](sdkconfig.loopback) keep eight loopback packet buffers and raise the TCP receive mailbox from six to 16 entries for this local viewer. The [slow-reader regression](results/diagnostics/README.md) shows how the two limits affected the same 500 ms pause.

Open the 115200 baud USB console, send a line, then wait for its response. `HELLO` prints the ELF digest. `CHECK` runs the TCP suite and `WS` runs the corresponding WebSocket suite. Each suite ends with `LOOP END PASS` or `LOOP END FAIL`. Allow at least 45 seconds per suite. For a single run use `AUDIO`, `VIDEO`, `FOUR`, `BRIEF`, `PAUSE`, `LONG`, `TAIL`, `SLOW`, `CANCEL` or `BOTH`. Prefix one with `WS ` for WebSocket, as in `WS BOTH`.

Compare the server's `END` record with `SINK` from the receiver. The local client checks JPEG boundaries, all tone bytes, record order, losses and slot returns. The desktop receiver separately checks JPEG dimensions and idle viewer takeover. Run cancellation followed by a complete capture. Compare heap figures only within the same build. Loopback measures local socket and scheduling costs and cannot predict radio throughput.

### Stopping during startup

Two optional USB commands exercise cancellation without granting credits. Prefix either with `WS ` to use WebSocket. Both leave the normal `CHECK` and `WS` suite order intact.

- `EARLY` closes immediately after the client reads `BEGIN`. The camera may still be initializing.
- `WARM` waits for the camera to return its first startup frame and then closes. The camera tests for cancellation before each of its four warmup grabs. An in-progress driver call can still block.

Collect individual `EARLY`, `WARM`, `CANCEL` and `BOTH` console responses with the transport and final status lines. Interleave a complete `BOTH` session on the other transport to check handoff. Run `python3 -B replay.py --cancel capture.txt` from this directory. This check requires the early close to begin within 50 ms and a warmup interruption to return one to three startup frames without reaching measured acquisition. The usual `CANCEL` consumes exactly 24 records. Older captures lack the detailed counters and continue to use their original, narrower replay.

Read `STREAM cancelled` after both workers have stopped, before the next transfer resets its queues. The `warmup` count covers discarded startup frames only. For an interrupted run without driver errors, check these identities.

- `acquired == returned == video + replaced + v_pending + v_failed`
- `blocks == audio + dropped + a_pending + a_failed`
- `slots + v_pending == 3`

The failed record flags mean that a write of the header or payload failed. A partial write can still leave bytes at the peer. Completed sends (`video`, `audio`) only establish acceptance by the socket. The USB test also compares them with the local receiver's `SINK cancelled` counts. It expects no failed writes because it closes at a credit boundary. Check `camera`, `mic` and `dma` independently. The local receiver measures `before_us` from reading `BEGIN` until it requests close, and `close_us` through the server's confirmation, including scheduler delay and diagnostic output. The narrower server `join_us` starts when cancellation is requested of the workers and ends when both have stopped. No timer cancels a driver call.

## What crosses the network

- [Video](main/camera.cpp) uses the stock [esp32-camera 2.2.0](dependencies.lock) driver at 320×240, JPEG quality 12. Only the OV2640 is accepted. Enable its hardware test bars, read the color bar bit in COM7, discard four startup frames and verify the register again before copying each measured frame. A failed check ends video capture. The driver assigns the cached color bar flag before writing the sensor, so that flag alone cannot confirm the setting. The receiver checks JPEG markers and dimensions. It does not inspect image content.
- [Audio](main/microphone.cpp) uses I2S0 PDM input, GPIO42 clock, GPIO41 data, signed 16-bit mono at 16 kHz. After five settling blocks each successful 20 ms read paces one **synthetic** 1 kHz block. The microphone buffer goes only to a local min/max calculation on the ESP. The Pi verifies every received byte against the tone fixture. No microphone PCM goes to the socket.
- [Transfer](main/main.cpp) owns the queues. A single driver frame lives in PSRAM. Three further 64 KiB PSRAM slots allow one JPEG to be sending, one pending and one being copied. A pending frame can be replaced. Sensor tasks never wait for network writes. The four audio slots hold 80 ms or 2,560 PCM bytes plus metadata and padding. A full queue drops the new block. The DMA overflow counter is separate from application drops.
- Each worker signals completion after stopping its driver and finalizing its report. The sender checks both completion flags **before** reading the queues. Observing completion only after an empty read could strand a final enqueue. After cancellation the owner waits for both workers before reusing any queue or slot. An in-progress camera grab may still take up to four seconds.

## Test cases

| Receiver case | What changes |
| --- | --- |
| `audio` | 100 blocks, plenty of credits. Establish delivery at 16 kHz. |
| `video`, `four` | 40 frames, one or four credits per grant. Compare a consumer asking for each frame with small batches. |
| `both` | Both producers run together with enough credits for the whole session. |
| `brief`, `pause`, `long` | Stop granting credits for 100, 500 or 2,000 ms after 32 records. The long run doubles both capture windows to leave room for recovery. |
| `tail` | Wait 2.65 seconds before the first grant. Only the first four blocks fit. The reader needs the producer's final count to detect the 96 missing blocks. |
| `slow` | Grant 160 records and stop reading video for 500 ms. A socket can absorb part of the pause. Compare send time and replaced frames with credit stalls. |
| `cancel` | Drop the connection while both producers are running. Follow with `both` to verify recovery. |
| `idle` | Hold a viewer without credits for 4.4 s. Claim the next session over the other transport and verify a stale close leaves the new session alone. This case uses both ports. |

## Reading the results

The driver measurements exclude startup frames and settling blocks. Camera timestamps start at the first DMA buffer, audio timestamps at completion of a block. Ages in microseconds stop immediately before sending. The receiver measures its own elapsed time and first complete video receipt after resuming grants. These clocks do not measure presentation time or one-way network latency.

`hold_us`, `send_us` and `credit_us` are maxima. `free`, `min` and `largest` describe internal 8-bit heap after capture, historical minimum free and current largest block. `psram` gives current free PSRAM. `stack`, `camera_stack` and `mic_stack` give lifetime minimum remaining stack bytes for the sender and the two producers. A disabled track reports zero for its own fields. Reconcile acquired with returned, video received plus replaced, and audio received plus dropped. DMA overflows fail the test even when the application queue balances.

## Wire format

Use TCP port 8123 or WebSocket port 8124 at `/stream`. Start with one ASCII byte. `V` requests video, `A` audio, `B` both and `L` the longer combined run. The server replies `BEGIN\n`. Each subsequent one-byte integer in 1…160 grants that many records. One data record has an ASCII line `V sequence age_us bytes\n` or `A sequence age_us bytes\n` followed by the exact payload. Each track starts numbering at zero before its queue. One credit also pays for the final `END key=value ...\n` record. WebSocket commands, lines and payloads each occupy their own binary message.

The TCP input timeout is four seconds. A WebSocket may stay open after four seconds of inactivity, but the next command can reclaim its expired session. Each transfer has a 20-second deadline checked between records and bounded socket writes. The HTTP server services the current grant synchronously, so a large grant can occupy that server task for the capture window. This is a dedicated bench endpoint. No other HTTP services share its worker.

## Why the DMA counter uses a critical section

A compile check on the actual SenseStream configuration rejected `static_assert(std::atomic_uint::is_always_lock_free)`. Enabling PSRAM on this S3 build selects ESP-IDF's [S32C1I workaround](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_libc/Kconfig#L213-L215). Its [toolchain setup](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_libc/project_include.cmake#L54-L59) adds `-mdisable-hardware-atomics` to the response file. Keep this setting. The [I2S overflow callback](main/microphone.cpp) uses a dedicated `portMUX_TYPE` around a single increment. The task uses the same lock to read and clear the count. Stream completion and cancellation flags are only used by tasks.

| Compiled with ESP-IDF 6.1.1, GCC 15.2.0, GNU C++26 | `atomic<uint32_t>::is_always_lock_free` | `atomic<uint64_t>::is_always_lock_free` |
| --- | --- | --- |
| S3 SenseStream, PSRAM enabled | false | false |
| S3 AirStation and modern C++ probe, PSRAM disabled | true | false |
| C6 AirStation | true | false |

The trait describes the compiler's guarantee for that build. It cannot establish actual timing, ISR suitability or how an operation on a particular address is implemented.

Use the [bench probe](../Bench/atomics.py) to check the active firmware compile commands. To compare S3 builds in assembly, build SenseStream and run `./check.sh air esp32s3` first. From the workspace root in the activated SDK shell, inspect the two function return values in the assembly. On this Xtensa toolchain `movi.n a2, 0` means false and `movi.n a2, 1` means true.

```sh
for app in SenseStream AirStation; do
    echo "$app"
    flags="Examples/$app/.build/esp32s3/toolchain/cxxflags"
    xtensa-esp32s3-elf-g++ "@$flags" -std=gnu++26 -Os -x c++ -S -o - - <<'CPP'
#include <atomic>
#include <cstdint>
extern "C" bool check_u32() { return std::atomic<std::uint32_t>::is_always_lock_free; }
extern "C" bool check_u64() { return std::atomic<std::uint64_t>::is_always_lock_free; }
CPP
done
```
