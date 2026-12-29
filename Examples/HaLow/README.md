# XIAO S3 and Seeed HaLow

**Start here** · [Camera and audio on two XIAOs](Media/README.md) · [USB and network checks](Link/README.md) · [Persistent delivery across reboots](Delivery/README.md) · [LILYGO T-Halow VER1](Lilygo.md) · [S3 binary messages over UART](Uart/README.md) · [Ethernet bridge probes](Bridge/README.md)

**Using LILYGO instead?** These boards use a separate TX-AH radio with a command interface. Start with the [USB-only experiment](Uart/results/README.md) and use the `thalow` profile. The MM6108 builds below target the Seeed expansion.

**The two S3s exchanged UDP and TCP data over HaLow and recovered after an access point reset.** Both use the US profile and a patched driver. The Canadian profile failed during startup. On 15 December 2026 we tested an 8 MB XIAO ESP32-S3 as the station and a 16 MB S3 Plus as the access point. The photographed module is a Quectel FGH100M-H, marked `FGH100MHAAMD`. SPI identified two MM6108 chips. It cannot identify the second module’s complete ordering code or antenna properties.

| Check | Standard S3 | S3 Plus | Observed result |
| --- | --- | --- | --- |
| Bus and board data | [1](results/sense-1.txt) · [2](results/sense-2.txt) · [3](results/sense-3.txt) | [1](results/plus-1.txt) · [2](results/plus-2.txt) · [3](results/plus-3.txt) | All six boots read chip ID `0x00000306`, passed bulk readback and reported 5,414 kbit/s over SPI. |
| Startup with `CA` | [1](results/sense-ca-1.txt) · [2](results/sense-ca-2.txt) · [3](results/sense-ca-3.txt) | [1](results/plus-ca-1.txt) · [2](results/plus-ca-2.txt) · [3](results/plus-ca-3.txt) | 48 host channel entries, three failed board file lookups per boot, then `LINK stopped boot=-1 provisioned=0`. |
| Startup with `US` | [Boot](results/us/sense-boot.txt) · [USB recovery](results/us/sense-usb.txt) | [Boot](results/us/plus-boot.txt) · [USB recovery](results/us/plus-usb.txt) | Three starts per board reached the USB prompt. Both reported MM6108 firmware 2.1.1 and Morselib 2.14.3. |
| Local UDP | [Three rounds](results/sense-local.txt) | [Three rounds](results/plus-local.txt) | The same C++ probe ran on each S3 over IPv4 loopback. Each clean burst returned 3/3. [Failure cases and reproduction](Link/README.md). |
| [UDP over HaLow](Link/README.md) | 8 MB station | 16 MB AP | [160/160 matches](results/link/steady.txt) across eight bursts. [AP reset](results/link/restart.txt) dropped traffic, then the station reconnected without a reset. |
| [TCP over HaLow](Link/README.md#choose-the-contract) | Sender | Verifying receiver | [20 transfers](results/link/tcp-long.txt) delivered 5 MiB at 0.720 Mbit/s median. [Partial transfer](results/link/tcp-restart.txt) failed, then two more succeeded. |
| [Paced media](Media/README.md) | OV2640 test bars, local PDM check, generated PCM | Measures usable audio and video | [Hear the effect of a 200 ms buffer](Media/results/playout.mp4). Both recorded TCP runs delivered everything. One missed 268 audio deadlines. |

The startup-only checks used no valid credentials. Each later link trial used an isolated, temporary network. These are short bench measurements with nearby boards. The reported 860–930 MHz antenna range includes [Seeed’s 902–928 MHz range](https://www.seeedstudio.com/Wio-WM6180-Wi-Fi-HaLow-Module-for-XIAO-p-6395.html). A frequency label alone cannot verify gain, matching or installation.

## Why startup stopped

A board configuration file (BCF) contains settings for a particular module. The [Seeed profile](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/configs/sdkconfig.defaults.seeed_xiao_esp32s3-seeed_xiao_mm6108) selects `bcf_fgh100mhaamd.bin`. [Morse Micro’s manifest](https://github.com/MorseMicro/morse-firmware/blob/919f27a6dc2d46a988682d6ff64dd3fdb9ffc465/WHENCE.md) lists this file for FGH100M-H (US).

1. The [SDK channel table](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/src/mmregdb/mmregdb.c#L116-L174) includes Canada. Both hosts found that table.
2. The [driver](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/driver/morse_driver/firmware_mbin.c#L492-L545) separately looks up the exact two-byte country in the embedded BCF. The station and AP images for both countries contain the same converted file. Its regional tags are `AU EU IN JP KR NZ SG US`.
3. The driver reported `Unable to find regdom section for 'CA'`. The Canadian configuration could not start the interface.

**Check the deployed bytes and the operation your caller needs.** The vendor’s `Validate BCF` step passed on all six diagnostic boots. Only startup exercised the regional lookup. For a network client, require a matching application reply before reporting end-to-end success.

The lab location was subsequently confirmed as the US. Both hosts now use `US`. For operation in Canada, select `CA` and obtain [manufacturer guidance for this exact module](Vendor.md) before attempting a link. [Morse Micro cautions against substituting another module’s BCF](https://community.morsemicro.com/t/correct-firmware-bcf-for-wm6108-fgh100m-h-on-pi-openwrt-and-seeed-wifi-halow-esp32/1617). A missing region in these builds establishes a software limitation. It does not establish the certification status of any module.

## Why the AP crashed

The US builds reached the USB prompt and joined. The Plus then crashed on the first UDP burst. We reproduced the [panic](results/link/crash.txt) with a symbolized PC in `mmint_umac_sta_data_get_umacd` and a fault address of `0x18`. The next frames involved looking up an interface address.

The [receive path](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/umac/datapath/umac_datapath.c#L529-L536) checks whether a frame belongs to the host's own station. This AP runs without a local station. [The lookup](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/umac/connection/umac_connection.c#L1803-L1816) can return null, which [the address comparison](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/umac/interface/umac_interface.c#L514-L536) cannot use.

The [local patch](ap-only.patch) checks for a valid station interface and a non-null station object before comparing addresses. It changes the host SDK only for `link 16`. With the same station image, radio firmware and board data, the [next attempt](results/link/fixed.txt) returned 20/20. The AP app grew by 16 bytes with no change in static data. This is evidence for a local fix on the pinned revision. Morse Micro labels [AP mode alpha](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/include/mmwlan.h#L1968-L1976). Recheck both patches when upgrading and retest the first packet, a sustained transfer and a forced restart.

## Check without hardware

Run from the workspace root. The host test needs Python 3, Bash, a C++26 compiler, `shasum` and loopback sockets.

```sh
./Examples/HaLow/check.sh
SANITIZE=1 ./Examples/HaLow/check.sh
```

The first command runs the original [five-request experiment](loopback.cpp), [synthetic diagnostic tests](test_replay.py), [board file tests](test_bcf.py), [archived results](test_results.py), checksums and the [firmware probe on the host](Link/check.sh). It also tests [TCP](Link/check_stream.sh) and replays the two USB streams from each [link experiment](Link/README.md). Both commands also check [persistent delivery](Delivery/README.md) and the [Ethernet callers](Bridge/README.md) locally. The second adds address and undefined behavior sanitizers to the standalone UDP and TCP tests, the delivery decisions, the two-process delivery test and the bridge tests.

After a `link` build set `build` to the printed scratch directory followed by `/halow/examples/link/build`. Check the exact application and its converted board file together.

```sh
python3 -B Examples/HaLow/bcf.py "$build/link.bin" \
    "$build/esp-idf/halow/components/firmware/bcf_fgh100mhaamd.bin.mbin" --require US
```

Expect exit 0 for `US`. Checking the same bytes with `--require CA` exits 1. [bcf.py](bcf.py) checks the embedded file and walks its length-delimited fields. A tag is necessary. Its presence alone cannot validate calibration, approval or a working radio.

## Rebuild the port

The [build script](build.sh) uses four cached files under `work/halow-check` by default. Set `HALOW_CACHE` to an absolute path for another offline cache. It verifies SHA-256 before extracting a fresh tree and again after adapting the community patch. The substitutions rename the AP example and update two lines of diff context for 2.14.3-esp32-1. The generated patch matches the one used for the earlier station and AP builds.

| Filename | Pinned input |
| --- | --- |
| `source.tgz` | [Morse Micro esp-halow 18a81cf](https://codeload.github.com/MorseMicro/esp-halow/tar.gz/18a81cfa971cfdb477b013cd0541ea70d2e05d32) |
| `mm-iot-sdk.tgz` | [mm-iot-sdk 4c1df88](https://codeload.github.com/MorseMicro/mm-iot-sdk/tar.gz/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5) |
| `morse-firmware.tgz` | [morse-firmware 919f27a](https://codeload.github.com/MorseMicro/morse-firmware/tar.gz/919f27a6dc2d46a988682d6ff64dd3fdb9ffc465) |
| `idf6.patch` | [siraisisatoru’s IDF 6 patch 765f031](https://github.com/siraisisatoru/esp-halow/commit/765f0316f0a6bbf433728bbbdbcb2a17f2d7c6d9.patch) |

Run from the workspace root with the local ESP-IDF 6.1.1 installation. The link profiles below are for a US bench. Always select the actual operating country.

```sh
# Activate your ESP-IDF environment first.
Examples/HaLow/build.sh porting_assistant 8
Examples/HaLow/build.sh link 8 US udp
Examples/HaLow/build.sh link 16 US udp
Examples/HaLow/build.sh link 8 US tcp
Examples/HaLow/build.sh link 16 US tcp
```

Each invocation prints its own scratch directory under `.build/`. Find the configuration, application, bootloader and flash manifest in that directory under `halow/examples/<role>/build/`. Keep the role and configuration with the image. Discard spent scratch directories between builds if space is tight.

| Arguments | Purpose |
| --- | --- |
| `porting_assistant 8` | Standard XIAO S3, 8 MB. Uses USB Serial/JTAG, DIO at 40 MHz and the diagnostic’s 2 MiB factory partition. |
| `porting_assistant 16` | Same diagnostic with a 16 MB flash header for the Plus. |
| `sta_connect vendor` | Reproduce the earlier station configuration with its 2 MB default. |
| `ap_mode vendor` | Reproduce the earlier AP configuration with its 4 MB default. Both vendor roles produce `sta_connect.bin`. |
| `link 8 US` | US station. Explicit USB provisioning only after successful radio initialization. |
| `link 16 US` | US AP. Both `link` builds use a 2 MiB factory partition. |
| `link 8 US tcp` / `link 16 US tcp` | Build both roles for the [TCP transfer](Link/README.md#choose-the-contract). Omitting the transport selects UDP. |
| `link 8 US media` / `link 16 US media` | [Camera and audio](Media/README.md). Both roles require octal PSRAM. |
| `link 8 US delivery` / `link 16 US delivery` | Queue and receiver with a dedicated 24 KiB NVS partition. The [delivery trial](Delivery/README.md) uses separate USB commands. |
| `link 8 US delivery-8s` | Repeat the station trial with a shorter scan interval limit. Pair with `link 16 US delivery`. |
| `link 8 CA` / `link 16 CA` | Canadian startup diagnostics. The pinned BCF lacks the region and the driver stops before provisioning. |

`link` defaults to the current US bench profile. No automatic fallback changes the selected region. The archived Canadian runs used the earlier application revision, before adding version reporting and scan limits.

The [original upstream builds and IDF 6 compatibility limits](../Hardware.md#radio-decision) remain separate. The community patch enables these experiments on IDF 6.1.1. Upstream still excludes this major version at the pinned revision.

## Reproduce the device checks

Check the printed module code, region, appropriate antennas and [host profile](../Hardware.md#radio-decision) before power-up. Verify each flash capacity with the [bench tool](../Bench/README.md). Flash the bootloader, partition table and application from one checked directory. Open the USB Serial/JTAG console **before reset** to capture early errors. Identify the running app against the flashed ELF. A late console connection can miss the whole report.

Run `porting_assistant` first. Its country placeholder is `??`. The [small diagnostic patch](mm6108-check.patch) prints the family and chip ID and rejects the wrong family. Keep the full [13 steps](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/examples/porting_assistant/main/porting_assistant.c#L56-L70). Expect ten passes, two steps without results (HAL initialization and hard reset) and one skip (BUSY with power saving disabled). The [SPI test](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/examples/porting_assistant/main/test_wlan_io.c#L408-L459) recorded 566 write/read pairs, 1,693,472 bytes in 2,502 ms each time.

For a fresh diagnostic, run `python3 Examples/HaLow/replay.py REPORT` on the complete vendor block from the title through the newline after the summary. CRLF and ANSI colors are accepted. The report alone cannot identify which board produced it.

For the `link` profile, compare the full ELF in `LINK boot` and follow startup to its terminal state. The pinned driver has no teardown after failed startup. [The caller](Link/link.cpp) returns without retrying initialization or asking for credentials. For `US`, check the MM6108 ID, firmware version, `provisioned=0` and `WIFI READY`. The [USB test](Link/README.md#verify-startup-without-association) distinguishes ready for provisioning from a connected link.

## Firmware cost

ESP32-S3, ESP-IDF 6.1.1, Espressif Xtensa GCC 15.2.0. The diagnostic uses GNU C23 at `-Og`. Link and local builds use `-Os`, GNU C++26 and GNU C23, with C++ exceptions and RTTI off. All sizes are bytes.

| Image | Flash profile | App binary | Static data |
| --- | --- | ---: | ---: |
| Diagnostic | 8 / 16 MB | 622,640 | 16,815 |
| Station · CA | 8 MB | 1,149,664 | 29,772 |
| AP · CA | 16 MB | 1,345,552 | 30,012 |
| Station · US | 8 MB | 1,150,176 | 29,868 |
| AP · US before fix | 16 MB | 1,346,384 | 30,108 |
| AP · US with fix | 16 MB | 1,346,400 | 30,108 |
| TCP station · US | 8 MB | 1,153,600 | 29,516 |
| TCP AP · US with fix | 16 MB | 1,351,344 | 29,756 |
| UDP loopback | 8 / 16 MB | 239,936 | 18,000 |

The [initial measurements](results/images.json) and [US profiles](results/us/images.json) include application, ELF, bootloader and partition hashes, radio firmware, source BCF and converted BCF. Static data sums DIRAM `.data`, `.bss` and `.noinit` from `python3 -m esp_idf_size --format json2 FILE.map`. It excludes instructions, RTC sections and runtime allocations. Both loopback images share an ELF digest and differ in their flash headers and binary hashes.

The archived files preserve each complete diagnostic block or application trace after a verified USB reset. The diagnostic blocks happen to be identical. The running ELF prefix was checked separately against each verified flash. Boot ROM lines, old bytes preceding reset, terminal colors and CRs were excluded. Incomplete SSH sessions were discarded. [Initial checksums](results/SHA256SUMS) and [US checksums](results/us/SHA256SUMS) pin the published captures. The US USB fixture adds `TEST` markers and retains `LINK` and `WIFI` events.

The [link captures](results/link/SHA256SUMS) pin the [UDP images after the AP fix](results/link/images.json), [TCP images](results/link/tcp-images.json) and [clean UDP builds](results/link/restore-images.json) after transport selection was added. The last pair has different ELF hashes and unchanged app sizes and static data. The USB host prepends its monotonic microsecond timestamp and event source. The crash capture ends at idle before the host exception. The two incomplete captures preserve actual gaps in the console logs. Both must fail replay. The [final steady run](results/link/restore.txt) matched 240/240 and the [second interruption](results/link/restore-restart.txt) confirmed recovery with those clean builds.
