# One build host, three USB ports

Use the [runner](bench.py) from the workspace root. A Mac builds firmware. An SSH connection carries the runner and selected binaries to the Linux USB host. Python, pyserial and esptool on that host handle USB. A separate Linux receiver on the test Wi-Fi can stop, restart or drop a reply while the USB console stays connected.

## Offline checks

```sh
python3 -B Examples/Bench/test_bench.py
python3 -B Examples/RoomMonitor/Host/test_capture.py
python3 -B Examples/Bench/replay.py
python3 -B Research/Board/analyze.py --runs 3 Examples/Bench/results/plus.txt
```

The first check validates the manifest, both binary headers, flash capacity and firmware identity. It simulates missing devices, damaged transfers and console resets without SSH. The other two read saved hardware results. The workspace's `./check.sh` runs these plus the application checks.

### Check the exact HTTPS image

For the [standalone HTTPS test](../HttpsSample/README.md), [combined uploader](../Control/Wifi/Upload/README.md) or [Room Monitor](../RoomMonitor/README.md#prepare-the-boards), add `--ca "$CA_FILE"` to the `flash` and `join` commands. Use the public certificate from the running Pi fixture. The runner compares it to the single complete PEM embedded in the application bytes it will send. When no `--ca` is supplied and the build directory contains `ca.pem`, that file is the reference. This checks a lab build input. It does not validate the server at runtime.

Wait for the build to finish. A previous binary and its matching ELF can both still exist when a rebuild has copied in a new certificate. [That happened on this bench](../Control/Wifi/Upload/Mismatch/README.md). The preflight tests cover a matching ELF with the wrong certificate, two certificates and an explicit peer certificate different from the cached copy.

## Prepare the Linux USB host once

The test account needs read and write access to the native USB serial ports. Verify serial access for the intended user before connecting. The reference boards enumerate as Espressif 303a:1001. Run the following on the USB host as that user.

```sh
mkdir -p ~/esp-bench
python3 -m venv ~/esp-bench/.venv
~/esp-bench/.venv/bin/python -m pip install esptool==5.7.0 pyserial==3.5
```

Match esptool to the active SDK after upgrades. The runner expects a stable link under `/dev/serial/by-id/`, a Python 3.10+ host and working SSH in batch mode. The runner and [stopped outbox reader](../OfflineStorage/Snapshot/README.md) allow 30 seconds to establish SSH over a slow link. A lost response after a command leaves the board state uncertain. Check the console or the saved data before repeating a write. The runner leaves SSH keys and the host’s SSH, radio and network configuration alone.

## Know which board will change

On the build host set `USB_HOST` to the user and host. Inventory never opens a port.

```sh
python3 Examples/Bench/bench.py --host "$USB_HOST" list
```

The first field is a short digest of the USB serial. Match it to a physically identified board and keep the mapping private. A digest is a convenient selector, not proof of identity. USB port numbers can change. The profile determines the required chip and physical capacity.

| Profile | Hardware | Typical build |
| --- | --- | --- |
| c6 | XIAO ESP32-C6, 4 MB | `Examples/Control/Wifi/.build/esp32c6` |
| plus | XIAO ESP32-S3 Plus, 16 MB | `Examples/Control/Wifi/.build/esp32s3` |
| sense | XIAO ESP32-S3 Sense, 8 MB | `Examples/SenseStream/.build/esp32s3` |
| thalow | LILYGO T-Halow VER1, 16 MB | `Examples/HaLow/Uart/.build` |

The `thalow` profile keeps the S3 in download mode after a probe to avoid restarting a factory radio test. Flashing starts the new application. A reset of the S3 alone leaves the separate radio powered. [Inspect radio state before resetting the host](../HaLow/Lilygo.md).

Set `C6_ID` to the identified C6 digest. **Probe resets the selected board. Flash replaces its bootloader, partition table and application.** Use these only on dedicated boards. Close other monitors first. A lock serializes invocations by this SSH user for one board. The runner checks the local manifest, application ELF digest, transfers each binary with a SHA-256 check, probes the chip and capacity, and resolves the same USB identity again before esptool writes. The profiles intentionally cover only these DIO 40 MHz layouts. A build or host check never flashes.

```sh
build=Examples/Control/Wifi/.build/esp32c6
python3 Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" probe
python3 Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" flash "$build"
```

## Capture the first application line

For the [durable Room Monitor](../OfflineStorage/Delivery/README.md), `--hold` extends one `--drop-after` disconnect to ten minutes. `--restart-at N` pulses USB reset 1.6 seconds after observing both the conversion and local save for N. It checks the new boot, reprovisions from memory and requires `--drain-after M`. This ends the run on a release at or beyond M from the **current** boot with depth zero. Specify a deadline covering both boots. Only this explicit experiment expects a reboot.

The [Room Monitor retry trial](../RoomMonitor/Trial/Retry.md) uses `room --reset` with `--drop-after 1 --require-backlog`. A receipt triggers `DROP`. The runner fails if every queued upload already has a result at the disconnect event. It also requires another lease and receipt. Omitting `--require-backlog` allows an idle reconnect.

By default, `console` requests no reset and sends no command. Use `console --reset` when a [Wio probe](../LoRa/README.md) or [GNSS receiver](../Gnss/README.md) prints its firmware identity just once at startup. **This restarts the selected board and runs its current firmware.** Confirm the physical board, attached hardware and installed image first. The console selects by USB digest alone. It does not probe the chip, check capacity or verify firmware before reset. Never select a board by port order.

For a verified C6 already running the Wio probe, capture into a private file outside the workspace.

```sh
capture=$(mktemp)
python3 Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --reset --seconds 5 > "$capture"
```

The runner opens the native USB Serial/JTAG port, clears old input, holds DTR inactive and pulses RTS for 180 ms. It keeps incoming bytes after release. Allow time for boot within `--seconds`. Add `--until` to stop at a matching line and fail if it never arrives. An ordinary console accepts reset only in receive-only mode. It cannot be combined with `--send` or `join`. The [Room Monitor capture](../RoomMonitor/README.md#capture-a-complete-boot) has its own explicit `room --reset` operation. It keeps one reader open through the clock, Wi-Fi and archive setup. On the C6, clearing input still left an old clock prompt ahead of the boot log. The capture now waits for the ROM's USB reset cause (`rst:0x15 (USB_UART_HPSYS),boot:`) before accepting the boot digest and prompt. A second reset fails the capture. This check is specific to the tested C6 USB path. A muted ROM or a different reset source needs a different synchronization point.

Keep the original console output private. It can include boot messages, identifiers or earlier output. Save only a reviewed, consecutive block of application rows for replay. For the Wio probe, start at `WIO begin`, retain any failure and check the reported ELF against the selected build. A timed capture can finish successfully even when the firmware failed.

## Start a Wi-Fi example

Use the [bench station component](../components/bench_wifi/bench_wifi.cpp) with the native USB console. The board prints `WIFI READY` with its ELF digest once per second. Provision only the selected build and board. Pipe a private test passphrase on stdin using a local password provider or a protected file outside the workspace. The runner checks the running ELF before sending the credential. Never put credentials in `--send`, the shell command line, source or test transcripts.

```sh
python3 Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    join "$build" --ssid "$TEST_SSID" --seconds 40 < "$PRIVATE_PASSPHRASE_FILE"
python3 Examples/Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --send STATUS --until '^WIFI status=' --seconds 5
```

Use an isolated WPA2 test network. The SSID is 1–32 bytes with no tabs or control characters. The passphrase is a single line of 8–63 bytes. Provisioning is private over SSH and plaintext on the dedicated USB cable. Credentials live in the driver's RAM for the session. The application never echoes them or saves them to NVS. Reprovision after reset. A join deadline limits the client wait. A provisioned board keeps retrying after that deadline.

| Station USB command | Effect |
| --- | --- |
| `STATUS` | Link state, RSSI, free heap and Wi-Fi worker stack headroom |
| `DROP` | Request a disconnect, then reconnect using the RAM configuration. The diagnostic Room Monitor `outage` profile defers this reconnect by 35 s |
| `SOURCE <IPv4>` | Select the display sender. Use 0.0.0.0 to clear. |
| `LOWPOWER` | Request a lower maximum Wi-Fi transmit power for the current boot. See [link experiment](../LocalLink/README.md). |

The USB worker and default event loop live until reset. The component disables station power saving to make latency comparisons easier. It is unsuitable for estimating battery life. The C6 selects its [built-in antenna](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/#hardware-overview). For S3 radio tests follow [Seeed's antenna instructions](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/#installation-of-antenna).

## Device evidence, 14 December 2026

The reference builds used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, GNU C23, size optimization, exceptions and RTTI off. The powered hub held all three devices.

| Application | Recorded observation |
| --- | --- |
| AirStation, C6 · [earlier build](results/air.txt) and [round 08](results/round08/air.txt) | Five bare-board boots per build. Every probe timed out and no sample was emitted. The digest changed from `bb2cee54…` to `dc82a1d4…` after the shared reader update. |
| [AirStation, replacement C6](../AirStation/README.md#scd40-on-the-replacement-c6) | Same `dc82a1d4…` image. Three complete SCD40 runs, then a reset after one reading followed by another six. The [two-C6 test](../AirStation/History/scd40/README.md) used different images. |
| [SenseCheck, 8 MB S3](results/sense.txt) | 24 USB sessions, 288/288 JPEG buffers returned, 384,000 microphone samples. Batches of 12 took 473,619–473,900 µs. Free internal RAM returned to 372,007 bytes after each. |
| [Plus size benchmark](results/plus.txt) | A read before preparing the fixture failed. After explicit PREPARE and a restart, three runs read back 173. The C and lab open/read/close medians were 137.375 and 137.148 µs. Internal RAM returned to 380,932 bytes. |

The original [USB starter](../Starter/README.md) passed three boots each on the [4 MB C6](results/starter-c6.txt), [8 MB Sense](results/starter-sense.txt) and [16 MB Plus](results/starter-plus.txt). On every boot, `HELLO` and `CHECK` returned the same token, a fresh token appeared after reset, and the heap check and rejection of `HELLO!` passed. Each recording starts with the local build metadata and SHA-256 digests. The two S3 applications had identical ELF digests and each measured 150,832 bytes. At offset 3 their image headers held `0x30` and `0x40` respectively. Their application binary and bootloader hashes differed. Match the flash profile to the physical capacity independently of the ELF digest.

The updated starter reports failed flash queries without aborting the console. The [C6](results/round08/starter-c6.txt), [Sense](results/round08/starter-sense.txt) and [Plus](results/round08/starter-plus.txt) again passed the full check on three boots each. App sizes were 133,712 bytes for C6 and 150,768 bytes for each S3. The two S3 images still had different flash headers despite a matching ELF. An [offline test](test_bench.py) substitutes a 16 MB probe for an 8 MB manifest and checks that no write follows. The new query error path was not induced on physical hardware.

For the original build and first four checks on this same Sense firmware, see [SenseCheck](../SenseCheck/README.md). For the settings benchmark's first test write and power-loss limits see the [Plus fixture](../../Research/Performance.md#timed-on-s3). Test the compiler's atomic guarantee against existing firmware builds with `python3 Examples/Bench/atomics.py Research/Board/.build/esp32s3 Examples/SenseStream/.build/esp32s3 Examples/AirStation/.build/esp32c6`.
