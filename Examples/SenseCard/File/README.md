# Time one generated file on the Sense

How long does a 4 KiB write block its caller? How long does the final sync take? Start with the [read-only slot check](../README.md) on the **8 MB XIAO ESP32-S3 Sense**. This is a separate image for a **dedicated, disposable FAT32 microSD card** with room for a new 1 MiB file. The image leaves the camera, microphone and radios off. A host check never flashes or accesses a card.

## Run once

1. Follow the [slot procedure](../README.md#prepare-the-board) through an empty-slot test and three successful card probes. Keep the same card installed. Leave GPIO7, 8 and 9 available for SPI and GPIO21 for chip select. Keep the LED idle.
2. Build from the workspace root. Use the same flash and PSRAM settings as the probe.

```sh
# Activate your ESP-IDF environment first.
lab=Examples/SenseCard/File
SANITIZE=1 "$lab/check.sh"
JOBS=2 "$lab/build.sh"
```

3. **The next commands replace the application on the selected ESP.** Confirm the physical board and private USB selector using [the bench instructions](../../Bench/README.md#know-which-board-will-change). Keep the shell open. Require the flashed ELF digest and `flash=8388608 psram=8388608` from HELLO. Neither boot nor HELLO starts the SPI bus.

```sh
set -eo pipefail
sense_file() {
    python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile sense --id "$SENSE_ID" "$@"
}
check_sense_file() {
    sense_file console --send HELLO --until '^FILE sdk=' \
        | grep -Fx "FILE sdk=v6.1.1 chip=esp32s3 flash=8388608 psram=8388608 elf=$elf"
}
elf=$(sense_file flash "$lab/.build/esp32s3" | sed -n 's/^FLASH verified elf=//p')
test "${#elf}" -eq 64
check_sense_file
```

4. **This command writes to the card.** Use a spare with no valuable data. The only destination is `SDTRIAL.BIN` in the root. The [firmware](main/main.cpp) sets `format_if_mount_failed=false`. The SDK helper still links FatFs formatting code. It never lists a directory, overwrites an existing file or deletes the generated file. FAT metadata can change even on failure. Keep the card inserted and power stable throughout.

```sh
set -eo pipefail
trial=$(mktemp -d)
sense_file console --send 'CREATE DISPOSABLE' --until '^END (PASS|FAIL)$' --seconds 120 \
    | tee "$trial/console.txt"
python3 -B "$lab/report.py" "$trial/console.txt" --elf "$elf" --expect complete > "$trial/report.json"
python3 -B "$lab/report.py" "$trial/console.txt" --elf "$elf" --expect complete --check "$trial/report.json"
```

Send one line with LF or CRLF on native USB. One attempt consumes the command for that boot, even when it fails. The host deadline only bounds the wait for USB. A timeout leaves the outcome uncertain. Preserve the log, keep power on and avoid repeating the write.

## Check the refusal

After a pass, power off and back on with the **same** card installed. Recheck the USB selector and run `check_sense_file` again. Repeat step 4 using a **new** capture directory and change both occurrences of `--expect complete` to `--expect exists`. This is another write request. It can create a file if the original entry is missing. Expect `step=create code=17` (`EEXIST`), zero bytes transferred and `END FAIL`. A second attempt in the original boot only checks the command guard.

The [exclusive create](main/trial.hpp) uses `O_WRONLY | O_CREAT | O_EXCL`. [IDF 6.1.1 maps those flags to FatFs FA_CREATE_NEW](https://github.com/espressif/esp-idf/blob/v6.1.1/components/fatfs/vfs/vfs_fat.c#L316-L336). An existing entry prevents the data path from running. The refusal alone cannot establish the contents of that file after a power cycle. Use a different disposable card for a fresh timing trial.

## Read the timing

- The first two bytes of every 256-byte page identify its block and position within that block. One task generates 256 blocks, calls `fsync` once, closes the file, reopens it read-only, compares every byte, checks EOF, closes, unmounts and releases SPI. `accepted` counts bytes returned by writes. `verified` counts fully matched blocks in bytes.
- A pass includes 256 timing pairs in file order. Each pair refers to one block written in the first pass and read in the second. The [replay](report.py) reports sums, medians, nearest-rank p95, first worst block and the number of calls lasting at least 20 ms. That threshold is a comparison point for future buffering tests. Choose a real deadline from the producer.
- `write_us` and `read_us` time individual calls. `sync_us` covers the final explicit sync. `total_us` includes bus setup, FAT mount, creation, data generation, verification and cleanup. USB reporting follows timing. The data buffer and timing arrays occupy 8 KiB of static storage. `heap` is free internal byte-addressable memory after the attempt. `stack` is the main task's remaining low-water mark in bytes at that point.
- Same-boot readback checks the mounted filesystem view. Card caches, power loss, concurrent producers and sustained capture remain open. Never size a media queue from this single run.

## Diagnose a failure

| Step | What to check |
| --- | --- |
| `profile`, `command` | Confirm the 8 MB board and exact command. A second request requires a fresh boot. |
| `bus`, `mount` | Recheck the read-only probe and a known-good FAT32 card. The [mount helper](https://github.com/espressif/esp-idf/blob/v6.1.1/components/fatfs/vfs/vfs_fat_sdmmc.c#L102-L128) can fail during device initialization or filesystem setup. |
| `create`, `write`, `short_write`, `sync`, `close_write` | Check the code and free space. A partial file may remain. Do not assume a failed sync lost or saved the data. |
| `reopen`, `read`, `short_read`, `mismatch`, `eof`, `close_read` | Preserve the card and log. Even a full byte count needs a clean EOF and close. |
| `unmount`, `release` | Treat cleanup as failed. Keep the first error and check `close_errno`, `unmount` and `release` for secondary failures. |

Bus, mount, unmount and release codes are `esp_err_t`. File calls report `errno`. A short transfer, mismatched block or trailing byte is a local failure with code zero. `sync_us=-1` means the sync was never attempted.

## Evidence

[Host tests](check.cpp) exercise the command, ordering, byte comparison, exclusive flags, partial transfers and cleanup against an in-memory fake. A scratch pattern that gave two sectors the same bytes failed the sector substitution test. Other scratch changes dropped exclusive creation, skipped sync or byte comparison and ignored close failure. Each failed the host suite. [Synthetic replay checks](test_report.py) cover complete and refused requests, missing rows, inconsistent timings, resets and errors. **No hardware results yet.**

### Why set the sentinel at the start of the trial?

One nonzero default put the entire 4,128-byte static timing record in initialized data. Assigning `sync_us = -1` on entry to [run](main/trial.hpp) let the linker keep the record in zero-initialized storage. [The linked images](results/layout.txt) differ by **4,112 application bytes**. The two DRAM sections together still occupy 22,476 bytes. This is a flash saving. No startup time was measured.

| Where the sentinel is set | Application bytes | .dram0.data | .dram0.bss | .flash.text |
| --- | ---: | ---: | ---: | ---: |
| Member initializer | 217,296 | 15,676 | 6,800 | 111,996 |
| Start of trial | 213,184 | 11,548 | 10,928 | 112,012 |

Both builds used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23 on ESP32-S3, `-Os`, exceptions and RTTI off. To reproduce the first row in a scratch copy, change `sync_us{}` to `sync_us{-1}` and remove the assignment in `run`. Build and run the host tests for each version. Inspect each image before rebuilding.

```sh
stem=Examples/SenseCard/File/.build/esp32s3/sense_file
shasum -a 256 "$stem.elf"
wc -c "$stem.bin"
xtensa-esp32s3-elf-size -A "$stem.elf" | grep -E '^\.(dram0\.(data|bss)|flash\.text) '
xtensa-esp32s3-elf-nm --defined-only -C -S "$stem.elf" | grep -F 'create()::'
```
