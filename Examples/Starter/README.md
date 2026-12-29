# XIAO USB starter

One C++ file and the native USB Serial/JTAG console. The app leaves user GPIOs, wireless, PSRAM and persistent settings alone. Build with a current stable [ESP-IDF installation](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/get-started/index.html) and its matching tools.

## Start a project

From this directory, copy the project into a new folder. These commands stop if the destination already exists. The copy builds independently of the handbook.

```sh
dest="$HOME/Projects/my-xiao"
mkdir -p "$HOME/Projects" &&
mkdir "$dest" &&
cp -R .gitignore AGENTS.md CMakeLists.txt README.md build.sh sdkconfig.defaults main "$dest"
```

In the copy, edit `project(xiao_starter)` in `CMakeLists.txt`. Replace `reply` in `main/main.cpp` with your first feature. Remove the console loop if unused, then drop unused headers and `PRIV_REQUIRES` entries. Keep the build profiles that fit your boards.

## Build and try it

In an activated SDK shell, choose one profile. The script only builds. It keeps configurations separate under `.build/`.

| Command | Physical board | Flash |
| --- | --- | --- |
| `./build.sh c6` | XIAO ESP32-C6 | 4 MB |
| `./build.sh sense` | XIAO ESP32-S3 Sense | 8 MB |
| `./build.sh plus` | XIAO ESP32-S3 Plus | 16 MB |

Verify the physical board, port and flash capacity first. With ESP-IDF 6.1.1 this starter produced identical application ELF digests for the two S3 profiles. Their image headers and bootloaders differed. Check the selected build’s `flasher_args.json` against the hardware. Flashing replaces firmware and the partition table. With `PORT` set to the verified USB port, the Plus example is `idf.py -B .build/plus -p "${PORT:?select a port}" flash monitor`. Use the matching directory for a different profile.

- Send `HELLO` followed by Enter. The greeting reports SDK, chip, physical flash bytes, a boot token and the application ELF digest. Repeat to verify the same running image and boot.
- Send `CHECK`. Compare configured and physical flash sizes, verify internal heap integrity and print current free bytes, minimum free bytes, largest block and remaining main-task stack at its high-water mark. Expect `END PASS`. Heap inspection is for deliberate diagnostics.
- Send `HELLO!` to check rejection. Expect `COMMANDS HELLO CHECK`. Reset and send `HELLO` again. Expect the same digest and a fresh token.

If a flash query fails, the console identifies the step (`physical_size` or `configured_size`), prints the SDK status and ends with `END FAIL`. Retry `CHECK` without resetting the board. If both queries succeed but the sizes differ, verify the selected build profile against the board before flashing again.

The public 64-bit token distinguishes test runs probabilistically. It lives in RAM. The app briefly enables the SDK's internal ADC entropy source before loading other drivers, then disables it. Keep that step separate from ADC and radio users, or remove it with the greeting. See [Espressif's RNG requirements](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/random.html).
