# Can I still trust the receiver's last fix?

**[Tested on an ESP32-S3 Plus](#s3-plus-on-the-bench).** Connect one Seeed L76K to a XIAO ESP32-S3 or ESP32-C6. The ESP reports fix status and counts over USB. Coordinates and UTC stay off the console. A second build exercises a loss of input and recovery while the receiver keeps running.

## Use the result

One task owns UART1 and the [receiver](main/receiver.hpp). In [the actual caller](main/main.cpp), give it a chunk after a successful read and consult it on **every** pass, including a read that returned zero bytes.

```cpp
receiver.feed({bytes.data(), static_cast<std::size_t>(read)}, now_ms);
const auto state = receiver.state(now_ms);
```

Only `State::fix` means the receiver recently claimed a valid satellite fix. A status screen can use the other states to explain why it cannot show a location.

| State | Meaning |
| --- | --- |
| `waiting` | The parser started less than three seconds ago and has no accepted GGA yet. |
| `no_fix` | Quality 0 revokes any fix immediately. A working receiver indoors may stay here. |
| `estimated` | Quality 6 indicates dead reckoning. |
| `fix` | Quality 1 or 2, plausible time and coordinates, valid hemispheres, and at least one satellite reported. |
| `timeout` | Three seconds have elapsed since startup or the last accepted report. This includes a stream full of unrelated sentences. |

The [decoder](main/receiver.cpp) consumes the L76K's default 1 Hz GGA format. It checks framing, printable bytes, XOR checksum, a supported talker (GN, GP, GL or BD), and 15 fields. Fixes require decimal UTC and coordinates. It ignores the altitude, dilution, and differential correction fields. The [Quectel L76K protocol, sections 2.1 and 2.2.2](https://uelectronics.com/wp-content/uploads/2026/01/Quectel_L76K_GNSS_Protocol_Specification_V1.1.pdf#page=13) defines the fields and quality codes. This is deliberately a health check for one message. For a client needing positions from several sentences, evaluate [libnmea for ESP-IDF](https://components.espressif.com/components/igrr/libnmea) and keep the application's freshness decision separate.

Time the report on the local monotonic clock at the end of a read. A repeated fix with the same UTC second as the last accepted fix cannot renew it. This simple guard targets a stuck 1 Hz output. It cannot establish chronological order, detect replay of multiple distinct times, or prove location accuracy. A bad checksum or truncated report leaves the old deadline unchanged. After a damaged sentence the next `$` starts a clean frame. A partial frame also expires at three seconds.

For a separate display task, copy the result with its original receipt time and check its age again when drawing. If the UART task stalls, a cached green indicator should expire on its own.

[ESP-IDF UART](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/peripherals/uart.html) owns a 2,048-byte RX ring. The application uses a 256-byte read buffer, a 128-byte line buffer and a queue of 32 UART events. A reported UART fault, read error or gap of three seconds between reads causes a flush and a new `Receiver`. This discards partial input, the previous fix, its duplicate marker and parser counts. Boot-wide byte and error counts survive. The 50 ms driver wait and scheduling can delay observation of an expiry. The parser assumes an owner that keeps up with UART data. The event queue itself can overflow under prolonged starvation.

## Set up the board

1. Keep USB and power disconnected while assembling. Use a XIAO with headers. Remove any camera, display or radio carrier first. Fit the carrier sockets and its supplied active GNSS antenna. Match 3V3 and GND against [Seeed's assembly photo and instructions](https://wiki.seeedstudio.com/get_start_l76k_gnss/). Reversing the board can damage it.
2. Give the antenna a view of the sky if practical. Connect one USB data cable. No separate power, battery, SD card, network or UART adapter is needed.
3. The carrier sends on XIAO D7. The [S3 and Plus pin tables](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) map D7 to GPIO44. The [C6 pin table](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/#hardware-overview) maps it to GPIO17. UART1 receives L76K TX there at 9,600 baud, 8N1. The application leaves TX unassigned and uses native USB Serial/JTAG for logging. The ESP ROM may still print on D6 during startup.
4. Leave reset and wake alone. The [original schematic](https://files.seeedstudio.com/wiki/Seeeduino-XIAO-Expansion-Board/GPS_Module/L76K/109100021-L76K-GNSS-Module-for-Seeed-Studio-XIAO-Schematic.pdf#page=2) documents internal pull-ups. [Seeed changed reset from D10 to D2](https://www.seeedstudio.com/L76K-GNSS-Module-for-Seeed-Studio-XIAO-p-5864.html). If `bytes` stays zero, power down and verify the fit, board revision, wake and reset before driving any control pin.

## Repeat locally

Choose the profile from the physical board. Both S3 variants receive on the same pin. Their flash headers differ. Use a separate build directory per profile and mode so an existing SDK configuration cannot select another size.

| XIAO | Profile | Flash | D7 RX | Directory below `.build/<mode>/` |
| --- | --- | ---: | ---: | --- |
| ESP32-S3, including Sense with expansion removed | `sense` | 8 MB | GPIO44 | `sense/esp32s3` |
| ESP32-S3 Plus | `plus` | 16 MB | GPIO44 | `plus/esp32s3` |
| ESP32-C6 | `c6` (default) | 4 MB | GPIO17 | `esp32c6` |

From the workspace root these commands test and build only.

```sh
./Examples/Gnss/check.sh
SANITIZE=1 ./Examples/Gnss/check.sh
# Activate your ESP-IDF environment first.
./check.sh latest
profile=plus  # plus, sense or c6
./Examples/Gnss/build.sh live "$profile"
./Examples/Gnss/build.sh gap "$profile"
```

[The host test](test_receiver.cpp) compiles the firmware decoder unchanged. It checks expiry immediately before and at the deadline, explicit loss and recovery, repeated UTC, invalid positions, every split and single-bit change of a fixed sentence, a stalled partial read, oversized input and reset at each split. [Synthetic log tests](test_replay.py) exercise all three profiles. They reject 39 inconsistent gap captures, including wrong RX pins, and check continuous traffic with and without fixes, loss and recovery. The same command also verifies [the seven archived captures](results/SHA256SUMS) and [recomputes the findings](test_results.py) against [the expected ELF digests](images.sha256).

## Run on a dedicated XIAO

Use [the bench inventory](../Bench/README.md#know-which-board-will-change) to identify the physical XIAO with the L76K attached. Set `BOARD_ID` to its USB digest and keep the same `profile` as the build. The following command replaces that board's bootloader, partition table and application. Flash each mode before capturing it.

```sh
mode=live  # use gap for the interruption test
case "$profile" in
    c6) build=Examples/Gnss/.build/$mode/esp32c6 ;;
    sense|plus) build=Examples/Gnss/.build/$mode/$profile/esp32s3 ;;
    *) exit 2 ;;
esac
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile "$profile" --id "$BOARD_ID" flash "$build"
```

On the same verified board, [open the USB console before resetting the ESP](../Bench/README.md#capture-the-first-application-line) to catch the one-time firmware identity. Keep the boot preamble private. Retain everything from the first `GNSS ready` row onward, including unexpected lines. Check the capture before sharing it.

```sh
case "$mode" in
    live) seconds=100 ;;
    gap) seconds=21 ;;
    *) exit 2 ;;
esac
private=$(mktemp -d)
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile "$profile" --id "$BOARD_ID" \
    console --reset --seconds "$seconds" > "$private/console"
capture="$private/$mode.txt"
sed -n '/^GNSS ready /,$p' "$private/console" > "$capture"
elf=$(shasum -a 256 "$build/gnss.elf" | awk '{print $1}')
if [ "$mode" = live ]; then
    python3 -B Examples/Gnss/replay.py --profile "$profile" --elf "$elf" --live --min-seconds 90 "$capture"
else
    python3 -B Examples/Gnss/replay.py --profile "$profile" --elf "$elf" "$capture"
fi
```

Both [offline checks](replay.py) require the expected RX pin and ELF, one boot, increasing timestamps and zero reported UART errors. `stack` measures minimum free task stack so far in bytes. If only `other` advances, the receiver emits checksummed traffic outside this GGA profile. Rising `rejected` indicates failed framing, checksum or report validation.

- **Live** — Count coverage from the first status showing a GGA. The command requires at least 90 seconds of coverage (`--live` defaults to 30), no timeout, status rows at most 1.5 seconds apart and a mean of at least 0.8 fresh reports per second for the nominal 1 Hz feed. A healthy `no_fix` stream passes. Acquisition and loss refer to visible changes of the logged state. A status row can span more than one sentence.
- **Gap** — After five reports the firmware discards incoming bytes for 4.5 seconds. Expect `timeout` while `bytes` increases and parser counts stay frozen, then `waiting` and at least five fresh reports after the flush. The checker allows 2.5–3.5 seconds from the first discard row to expiry. The exact three-second boundary is tested on the host.

## S3 Plus on the bench

One XIAO ESP32-S3 Plus with a Seeed L76K ran both modes on D7 (GPIO44). A separate flash probe established the 16 MB capacity. The two S3 profiles share a pin and ELF. The [status logs](results/) contain no coordinates, UTC, raw NMEA or device identifiers.

**Continuous input.** A [100-second capture](results/live1.txt) recorded 99 GGA reports, all accepted as fixes. The first fix appeared at 897 ms ESP uptime and the last at 99,837 ms, spanning 98.94 seconds. The UART delivered 56,730 bytes, including 1,021 other checksummed sentences. The log showed no repeats, rejected sentences, UART errors or observed loss of fix. Minimum free task stack was 2,888 bytes.

**Deliberately discarded input.** In four separate ESP resets the fifth report appeared 50 ms before the first discard row. All four runs expired the previous state 2,950 ms after that row, exactly 3,000 ms after the fifth report. The UART kept receiving bytes through the pause. Each flush cleared the parser counters and produced `waiting` before the next accepted GGA.

| Capture | State before timeout and after recovery | Pause to flush | Bytes in that interval | Flush to first GGA | Reports after flush |
| --- | --- | ---: | ---: | ---: | ---: |
| [Gap 2](results/gap2.txt) | `no_fix` | 4,520 ms | 1,702 | 430 ms | 12 |
| [Gap 3](results/gap3.txt) | `no_fix` | 4,510 ms | 1,710 | 440 ms | 12 |
| [Gap 4](results/gap4.txt) | `no_fix` | 4,520 ms | 1,726 | 430 ms | 12 |
| [Gap with a fix](results/sky.txt) | `fix` | 4,520 ms | 2,920 | 430 ms | 14 |

Treat a busy UART and a recent fix as separate facts. The last run shows why a display should expire a fix even as the byte counter rises. The receiver remained powered during each software gap. These times measure parser recovery. Cold acquisition, real loss of satellite reception, physical disconnection, position accuracy and sustained stack margin remain unmeasured. The C6 and 8 MB S3 profiles have build and host checks only.

### When a longer live run failed

The same live firmware ran for [240 seconds without a programmed gap](results/long-live.txt). All 206 accepted GGA reports indicated a fix. The ESP counted 143,446 bytes, 2,405 other checksummed sentences, one repeated fix, zero rejections and zero UART errors. Even so, the last fix expired twice.

| ESP uptime | State | What changed |
| ---: | --- | --- |
| 155,907 ms | `fix` | The log first showed fix 142 at 96,870 bytes. |
| 158,307 ms | `timeout` | The byte counter was still at 96,870. |
| 159,317 ms | `timeout` | Another 716 bytes contained 12 other sentences and one repeated fix. The accepted count stayed at 142. |
| 159,677 ms | `fix` | Fix 143 ended the first timeout after 1,370 ms. |
| 201,657 ms | `fix` | The log first showed fix 178 at 123,410 bytes. |
| 204,057 ms | `timeout` | Another 32 bytes and two other sentences left the accepted count at 178. |
| 204,167 ms | `fix` | Fix 179 ended the second timeout after 110 ms. |

**A repeat cannot refresh an expired fix.** Here the repeat counter rose after the first timeout had already begun. The log records state changes immediately and otherwise samples counters roughly once a second. A row can show a report received earlier, so subtracting the first row showing a fix from the timeout row does not measure the three-second expiry threshold.

The ordinary `--live` check rejects this capture. [The archive test](test_results.py) requires that rejection and checks both windows, including recovery, against the status rows. Both timeouts preceded LoRa traffic on the bench. No physical loss of signal was recorded independently. These observations establish the decoder's behavior and leave the cause of the interruptions open.

### A second four-minute run

The [same live Plus image](results/alongside.txt) ran while the other two USB devices exchanged [LoRa readings](../LoRa/Delivery/README.md). This time all 240 reports indicated a fix. The receiver counted 162,169 bytes, 2,640 other sentences and zero repeats, rejections or UART errors. The continuous check passed. The radio trials used previously captured observations as input so the outcomes could be compared across resets. This new observation measured the independent GNSS stream on the third board.

The earlier timeouts remain part of the regression suite. One clean run cannot establish how often outages happen, what caused them or how a receiver would behave sharing a board and a power supply with a radio.

### What if the UART owner stops running?

The gap test keeps reading. The [backlog experiment](Backlog/README.md) leaves the driver receiving for five seconds without a reader. On the Plus, a fourfold increase in ring capacity removed the overflow signal. Both rings still held stale input. Check the owner's elapsed time before assigning a new timestamp to queued bytes.

## Evidence

Host tests passed with Apple Clang 21.0.0 in C++26 mode at `-O2`, including AddressSanitizer and UndefinedBehaviorSanitizer. The C6 and S3 builds use ESP-IDF v6.1.1 with its matched RISC-V and Xtensa GCC 15.2.0 (`esp-15.2.0_20251204`), GNU C++26, GNU C23 and `-Os` with exceptions and RTTI off. Only SDK components are required. [CMake](CMakeLists.txt) pins the application version to `1` so changes to the surrounding Git checkout do not alter the image identity.

| Profile | Application bytes | ELF SHA-256 |
| --- | ---: | --- |
| `c6` · live | 151,168 | `c4fe1bb2e862167042fa9fb9833396b480545a4f10f2ea27048f57d573fbff56` |
| `sense` · live | 161,776 | `c7992c0527dac2df40445df2f9e34f161743c88a3854cef25789e2002e746d2a` |
| `plus` · live | 161,776 | `c7992c0527dac2df40445df2f9e34f161743c88a3854cef25789e2002e746d2a` |
| `c6` · gap | 151,360 | `eee988ab416211aebd4dbbe55d149ba27aad1ba9b31d315ee2da496c09d6bb99` |
| `sense` · gap | 161,952 | `659e2b13123e99a31857a0d7533a05734fcecdf6878a927bbcd8358a9fb682f3` |
| `plus` · gap | 161,952 | `659e2b13123e99a31857a0d7533a05734fcecdf6878a927bbcd8358a9fb682f3` |

All six images passed the local [bench preflight](../Bench/bench.py) for their selected profile. Each failed both mismatched profiles. Compare application, bootloader and partition binaries, ELF files and flash arguments with [the reference hashes](images.sha256) after building all six. Run `shasum -a 256 -c images.sha256` from this directory. The 8 MB and 16 MB S3 builds share an ELF for each mode. Only the physical board and flash headers can settle the capacity. [LoRa shows the same distinction](../LoRa/README.md#what-does-the-elf-hash-prove).
