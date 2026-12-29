# Does a Wio-SX1262 answer on SPI?

**[Five passes on each of two boards](#wired-probe-results).** This ESP-IDF example resets the radio, requests RC standby, checks the status, then selects and reads back GFSK followed by LoRa. It stops in standby. No channel, oscillator, receive or transmit command is issued. The application starts neither Wi-Fi nor Bluetooth.

A pass shows the device responds like an SX126x to this command sequence. Several models share the protocol. Check the module label separately. The probe cannot identify the exact silicon, prove every wire is connected, test the antenna or establish a link.

## Wired probe results

We reset each ESP separately for each run. The S3 kit used an 8 MB XIAO and the 30-pin socket. The 4 MB C6 used the separate header carrier. Each link contains consecutive application logs for that board and version.

| Probe | S3 kit | C6 header | Observation on both |
| --- | --- | --- | --- |
| Original, `9125701` | [3 stops](results/s3-b2b-original.txt) | [3 stops](results/c6-header-original.txt) | The first `GetStatus` after reset returned `0x2a`. The probe stopped before sending a command to select standby. |
| Temporary diagnostic | [1 run](results/s3-b2b-diagnostic.txt) | [1 run](results/c6-header-diagnostic.txt) | The same initial error appeared. Continuing once to `SetStandby(RC)` produced `0x22` on the next status read. Both packet types read back correctly. |
| Current | [5/5 passed](results/s3-b2b-final.txt) | [5/5 passed](results/c6-header-final.txt) | Request standby first. Read `0x22` for status, then `0x00` for GFSK and `0x01` for LoRa. |

**Check status after a command you issued.** [Semtech's SX126x driver v2.5.0](https://github.com/Lora-net/sx126x_driver/blob/v2.5.0/src/sx126x.h#L512-L544) distinguishes the current mode from the previous command's status. In `0x2a`, bits 6–4 report RC standby, while bits 3–1 report execution failure. We have no explanation for the initial failure bits. The [current sequence](main/probe.hpp) sends standby first and still rejects `0x2a` on **every** read. The command field in `0x22` is reserved. The probe checks mode and rejects known command errors, then requires two different packet types as independent evidence that writes took effect.

[The offline test](test_results.py) checks all 18 blocks against the expected firmware, row order, bytes and outcome. It also substitutes `0x2a` at each current read while keeping `result=ok` and requires rejection. The original hashes come from the manifest at `9125701`. The temporary builds' ELF hashes matched the verified flash records. Those builds were not retained. The [current hashes](images.sha256) cover all three profiles. [Transcript hashes](results/SHA256SUMS) detect edits. Identical replies contain no run ID, so the separate reset count comes from the capture procedure.

The 16 MB S3 Plus profile passed build and local image checks only. Missing hardware, power cycling and radio performance were outside this probe.

## Choose the two boards

Use the 8 MB XIAO ESP32-S3 kit radio on its board-to-board connector and the separate Wio radio on a 4 MB XIAO ESP32-C6 with headers. A 16 MB S3 Plus can also carry the kit radio. Leave the GNSS carrier, camera, SD card and other peripherals off these two hosts.

- **Kit** — [Seeed S3 kit](https://www.seeedstudio.com/XIAO-ESP32S3-for-Meshtastic-LoRa-with-3D-Printed-Enclosure-p-6314.html), [instructions](https://wiki.seeedstudio.com/xiao_esp32s3_%26_wio_SX1262_kit_for_meshtastic/) and [30-pin schematic](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Schematic_Diagram_Wio-SX1262_for_XIAO.pdf). Use only the B2B socket. Pins on its side rows can carry different signals from the host pins below them. Never run headers through both boards. To preserve an existing Meshtastic installation, use the detachable radio on a dedicated S3 with the right socket. Follow [Seeed’s removal instructions](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) if moving a module.
- **Separate carrier** — [Wio-SX1262 for XIAO, SKU 113010003](https://www.seeedstudio.com/Wio-SX1262-for-XIAO-p-6379.html), [V1.0 schematic](https://files.seeedstudio.com/products/113010003/Wio-SX1262%20for%20XIAO%20V1.0.pdf). Match the two rows of seven pins by 3V3, GND and VIN. Confirm the button goes to D0 and NSS to D4. The kit firmware expects different pins. This probe uses its own mapping.

Disconnect USB and any battery before fitting hardware. Attach the supplied regional LoRa antenna on **each radio’s** IPEX connector before powering either host. Old firmware could transmit as soon as it boots. Leave the host's separate 2.4 GHz connector alone. Keep the two host identities tied to the physical carriers. If the pin labels or carrier revision disagree with these diagrams, stop and check the board before driving pins.

| Connection | S3 kit B2B GPIO | Separate carrier pin | XIAO C6 GPIO |
| --- | ---: | --- | ---: |
| SCK / MISO / MOSI | 7 / 8 / 9 | D8 / D9 / D10 | 19 / 20 / 18 |
| NSS | 41 | D4 | 22 |
| NRESET | 42 | D2 | 2 |
| BUSY | 40 | D3 | 21 |
| RF_SW1, held low | 38 | D5 | 23 |
| DIO1, unused | 39 | D1 | 1 |

Pin references include the [S3 and Plus](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/), [S3 Meshtastic board definition](https://github.com/meshtastic/firmware/blob/master/variants/esp32s3/seeed_xiao_s3/variant.h), [C6](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/) and [Wio module datasheet](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Wio-SX1262-N_Module_Datasheet.pdf). The last describes both the IPEX and SMT antenna variants.

## Build without hardware

From the workspace root, use the matched SDK environment. The checks exercise the [actual command list and decoder](main/probe.hpp), floating MISO patterns, command errors, each possible packet-type byte and edited synthetic serial captures.

```sh
./Examples/LoRa/check.sh
SANITIZE=1 ./Examples/LoRa/check.sh
# Activate your ESP-IDF environment first.
./check.sh latest
cd Examples/LoRa
./Compiler/check.sh
./build.sh s3-b2b
./build.sh c6-header
./build.sh plus-b2b
```

| Radio attachment | 8 MB S3 | 16 MB S3 Plus | 4 MB C6 |
| --- | --- | --- | --- |
| Kit on B2B socket | `s3-b2b` | `plus-b2b` | Unsupported |
| Separate V1.0 via headers | Unverified | Unverified | `c6-header` |

Each profile has a separate SDK configuration and build directory. Use ESP-IDF 6.1.1 and its matched 15.2.0 compilers, size optimization, GNU C++26 and C23, no exceptions or RTTI. The project uses only SDK components. The [build script](build.sh) checks the toolchain, serial console, flash size setting and language flags. Confirm the **actual** flash size and carrier independently before flashing.

The 20 December 2026 builds linked with project version `1`. These sizes count the application binary only. All three images contained the SHA-256 of their own ELF file. The [bench preflight](../Bench/bench.py) accepted each profile and rejected both mismatched XIAO profiles.

| Profile | App bytes | ELF SHA-256 |
| --- | ---: | --- |
| `s3-b2b` | 168,512 | `26d7d3e567057d6b67deb6edc82b6a7f48e31fc735c144b3a5bfa63293f66b80` |
| `plus-b2b` | 168,512 | `26d7d3e567057d6b67deb6edc82b6a7f48e31fc735c144b3a5bfa63293f66b80` |
| `c6-header` | 149,232 | `38febc6fd52f9322e416bec9b6362099d2d1a7bc35fa876b2ec3fb414f3eef61` |

### What does the ELF hash prove?

**Both S3 profiles print the same ELF hash.** The 8 MB and 16 MB versions produced identical ELF files. The two application binaries differ at byte offset 3 (`0x30` versus `0x40`) and in their appended SHA-256 hashes. The bootloaders differ in the same places. `flash_args` explicitly selects 8 MB or 16 MB. Keep the full build together and match the physical flash capacity before writing. A replay can check the carrier and linked code only.

After building all three profiles, compare the local images and flash arguments against [the reference hashes](images.sha256) with `shasum -a 256 -c images.sha256`. If the hashes change, check the source, build settings and SDK version before recording a new result.

### Why fill the result directly?

The [SPI exchange](main/main.cpp) creates a named `std::expected<Bytes, Failure>` on the success path. Its default constructor value-initializes the three-byte array, so a two-byte response retains a zero in the last position. The driver copies the response into that array after checking completion. Every failure returns `std::unexpected`.

Returning a separate `Bytes bytes{}` through the converting constructor produced a warning about the error storage at the success return. The [small reproduction](Compiler/readback.cpp) uses only standard headers. The call site checks the result before reading either member. These were the [compile-only results](Compiler/check.sh) for `esp-15.2.0_20251204` with `-Wall -Wextra -Werror`.

| GNU C++26 build | Return a separate array | Fill the named result |
| --- | --- | --- |
| Xtensa S3, `-Os` and `-O2` | `-Wmaybe-uninitialized` | Passed |
| RISC-V C6, `-Os` and `-O2` | Passed | Passed |

Keep warnings enabled and try the specific caller on both targets. The script also accepts a future compiler that builds both spellings cleanly. It makes no claims about runtime cost.

## Verify a physical board

From `Examples/LoRa`, select one verified [bench board](../Bench/README.md#know-which-board-will-change). Set `USB_HOST` and `BOARD_ID` from the inventory. **Flashing replaces the selected ESP's bootloader, partition table and application.** Confirm the radio, carrier pins and physical flash capacity first. The bench profile `sense` selects an 8 MB S3.

```sh
profile=s3-b2b
case "$profile" in
    s3-b2b)    board=sense; chip=esp32s3 ;;
    plus-b2b)  board=plus;  chip=esp32s3 ;;
    c6-header) board=c6;    chip=esp32c6 ;;
    *) exit 2 ;;
esac
build=".build/$profile/$chip"
python3 -B ../Bench/bench.py --host "$USB_HOST" --profile "$board" --id "$BOARD_ID" flash "$build"
```

After verified flash, [open the console before each reset](../Bench/README.md#capture-the-first-application-line). Keep the USB output private, including the boot preamble. Save everything from the first `WIO begin` onward. Verify one uninterrupted run at a time against the flashed ELF. A failed replay leaves the capture available for diagnosis.

```sh
(
    set -eu
    private=$(mktemp -d)
    echo "Private captures in $private"
    elf=$(shasum -a 256 "$build/wio_probe.elf" | awk '{print $1}')
    for run in 1 2 3 4 5; do
        python3 -B ../Bench/bench.py --host "$USB_HOST" --profile "$board" --id "$BOARD_ID" \
            console --reset --seconds 5 > "$private/$run.console"
        sed -n '/^WIO begin /,$p' "$private/$run.console" > "$private/$run.txt"
        python3 -B replay.py "$private/$run.txt" --profile "$profile" --elf "$elf"
    done
)
```

For a local USB board with the SDK active, use `idf.py -B "$build" -p "${PORT:?select the verified board}" flash monitor` instead. Reset the ESP with the USB Serial/JTAG monitor attached at 115200. Save the complete application block without timestamps and run the same [single-run replay](replay.py). Review captures before sharing them.

The [firmware](main/main.cpp) waits one second after boot, pulls reset low for at least 200 µs, waits for initialization and clocks SPI2 at 1 MHz in mode 0. The [Semtech SX1261/2](https://www.semtech.com/products/wireless-rf/lora-connect/sx1262) [data sheet, rev. 2.2](https://w2.electrodragon.com/Chip-dat/SemTech-dat/SX1262-dat/DS_SX1261_2%20V2-2.pdf) describes reset and BUSY in §8, packet types in §13.4 and status in §13.5.

Each `rx` field prints three hex bytes, padding a two-byte response with a final zero. A successful write records a completed SPI transaction. The following readback checks what the radio applied. A fixed zero read cannot pass both type checks.

| Observation | First check |
| --- | --- |
| `operation=busy` | The input has a pull-up. Check for a missing carrier, wrong reset/BUSY pins or a module still initializing. |
| `operation=queue` or `result` | Keep the SDK error. Reset before another attempt. |
| `result=mode` | Check reset, chip select, supply, MISO and carrier profile. All-zero and all-one replies fail here. |
| `result=command` or `type` | Compare the failing read with the preceding command. Check MOSI, clock and status bits. |

The main task owns the bus for this one-shot run. Each command has separate 100 ms budgets for BUSY, SPI queue admission and completion. Polling and tick scheduling add jitter. The [queued SPI API](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/peripherals/spi_master.html) can still hold a transaction after its caller times out. This example stops at the first error and keeps the single descriptor, inline buffers and device alive until reset. A service that retries on the same boot must reclaim any outstanding transaction first.

A separate missing-carrier test could remove the header module with all power disconnected, check for a visible failure on the bare host, then power down again and reattach it. Require both type readbacks after reattachment. For raw point-to-point delivery, continue with [two radios and a lost reply](Pair/README.md). Meshtastic interoperability is a separate question.
