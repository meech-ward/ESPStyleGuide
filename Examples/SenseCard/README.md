# Check the Sense microSD slot over SPI

Can the standard 8 MB [XIAO ESP32-S3 Sense](../../Hardware/Sense.md) identify a card repeatedly? This USB diagnostic initializes SD memory, asks for status and reports geometry. It never mounts a filesystem, formats, reads data sectors or writes card data. It leaves the camera, microphone and radios idle.

## Prepare the board

1. With USB and any battery disconnected, seat the camera expansion board. Leave the slot empty for the first boot. [Seeed's pin table](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) assigns clock, MISO and MOSI to GPIO7, 8 and 9. Leave D8, D9 and D10 free. **GPIO21 selects the card and drives the user LED.** Flash this program before inserting a card if the previous program could blink that LED.
2. Use the [three-port bench procedure](../Bench/README.md#know-which-board-will-change) to identify the board. Verify the expansion by sight. The 16 MB Plus uses the same chip. Recheck the USB selector after reconnecting.
3. From the workspace root, build and run the host checks. These commands leave USB alone.

```sh
# Activate your ESP-IDF environment first.
JOBS=3 Examples/SenseCard/build.sh
SANITIZE=1 Examples/SenseCard/check.sh
```

On the dedicated bench set `USB_HOST` and `SENSE_ID` privately. **The next commands reset the selected ESP and replace its firmware.** Check that probe identifies an 8 MB S3 before flashing.

```sh
sense_card() {
    python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile sense --id "$SENSE_ID" "$@"
}
sense_card probe
sense_card flash Examples/SenseCard/.build/esp32s3
```

## Check each setup

Open native USB Serial/JTAG at 115200. Send one command per line and wait for its reply. The bench runner can send the same commands.

```sh
set -eo pipefail
trial=$(mktemp -d)
{
    sense_card console --send HELLO --until '^CARD sdk='
    for attempt in 1 2 3; do
        sense_card console --send CHECK --until '^END (PASS|FAIL)$' --seconds 15
    done
} | tee "$trial/console.txt"
```

- **HELLO** gives the SDK, chip, flash, PSRAM and application ELF digest. Match the digest to the flash result. Expect `flash=8388608 psram=8388608` on this board. Resolve missing PSRAM separately before adding media.
- **Empty slot.** Expect three `END FAIL` replies with increasing `n`. An initialization error is consistent with an empty slot. The driver has no card-detect pin here. A loose expansion board can give a similar result.
- **Spare card.** Remove power, insert a spare microSD card, reconnect, then repeat HELLO and all three checks. Expect three `END PASS` replies with stable sector count, 512-byte sectors and a positive clock up to 20,000 kHz. Multiply sectors by 512 using 64-bit arithmetic for reported bytes. [Seeed's storage guide](https://wiki.seeedstudio.com/xiao_esp32s3_sense_filesystem/) recommends FAT32 up to 32 GB for file use and describes the normally connected J3 pads. Leave those pads alone. No formatting is needed here.

Keep the complete replies including failures. The runner stops when it sees either END line. Check the verdict yourself. The 15-second console deadline bounds the host's wait. A missing verdict is inconclusive.

## Replay a capture

Set `elf` to the SHA-256 from the verified flash. Use `setup=empty` for the empty slot or `setup=card` for the powered-down insertion test. Run the next commands for each capture in its own directory.

```sh
lab=Examples/SenseCard
python3 -B "$lab/report.py" "$trial/console.txt" --elf "$elf" --expect "$setup" > "$trial/result.json"
python3 -B "$lab/report.py" "$trial/console.txt" --elf "$elf" --expect "$setup" --check "$trial/result.json"
```

[The checker](report.py) expects three consecutive replies. It accepts only initialization timeouts (`init`, 263) as the proposed empty-slot baseline. Preserve any other result as inconclusive. Even three timeouts cannot prove that the slot was empty. Confirm the physical setup. No boot token is present, so an unobserved reset between console sessions may escape detection. No measurements from a board are included yet.

## Read the result

[One task](main/main.cpp) owns the SPI host and device until reset. [Each CHECK](main/probe.hpp) requests the 400 kHz probing clock again because [IDF initialization](https://github.com/espressif/esp-idf/blob/v6.1.1/components/sdmmc/sdmmc_init.c) can switch to a higher clock. Each attempt uses a new card descriptor and releases it after successful initialization, including on status failure. A repeated CHECK leaves the card powered. Repeat from power off to check a cold start.

| Fault | Next check |
| --- | --- |
| `bus`, `driver`, `attach` | Startup failed. Inspect pin conflicts and the SDK error code. Reset after correcting the setup. |
| `clock`, `init`, `status` | Retry CHECK. If it repeats, remove power before inspecting seating or substituting a known good card. |
| `geometry` | The descriptor fails this example's SD type, size or clock checks. The example reports `ESP_ERR_INVALID_RESPONSE` for this local rejection. |
| `release` | Stop and reset. Failed cleanup takes precedence over any status error and blocks further probes. |

`us` covers the probe call, including cleanup. `heap` is free internal byte-addressable memory after the call. `stack` is the main task's low-water mark in bytes. `clock_khz` comes from the controller configuration. These numbers cannot establish sustained throughput. IDF reads card identification registers internally. The application omits card identifiers and names from its output.

A pass covers [SPI initialization](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/api-reference/peripherals/sdspi_host.html), plausible geometry and a successful [status command](https://github.com/espressif/esp-idf/blob/v6.1.1/components/sdmmc/sdmmc_cmd.c#L936-L940). The public function discards the status word. Filesystem health, available space, durable writes and capture under load need separate evidence.

Once the empty slot and card have been checked on hardware, the [generated file experiment](File/README.md) uses a separate firmware image and an explicit command to write a new file to a disposable FAT32 card. This diagnostic stays read-only.

## Evidence

The [host test](check.cpp) simulates failed initialization, recovery, frequency reset, invalid geometry, status failure and failed cleanup. A scratch change that ignored the status error failed the test. Physical results with and without a card are still open.

The 8 MB S3 build linked at 180,672 application bytes with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, GNU C23, `-Os`, exceptions and RTTI off. [The build](build.sh) checks for accidental links to common sector I/O, FAT and card printing APIs. That check covers named symbols only.
