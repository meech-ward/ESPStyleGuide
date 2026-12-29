# RoomAir BLE console

Use an **8 MB XIAO ESP32-S3 with its 2.4 GHz antenna attached** as the second board for
[RoomMonitor](../README.md). Only USB Serial/JTAG and BLE are used on the
S3. The bench profile is named `sense`. No camera, SD card or Wi-Fi setup is required on the console.

This is an open lab profile. A matching name and UUID select a device without
authenticating it. Run one monitor in an isolated test area. Other nearby
centrals can connect and change the setting. The revision protects against
unintentional stale edits and grants no authority.

## Build and exercise

From the repo root, with the repo SDK installed, these commands use no boards.

```sh
./Examples/RoomMonitor/BleTest/check.sh
SANITIZE=1 ./Examples/RoomMonitor/BleTest/check.sh
# Activate your ESP-IDF environment first.
./Examples/RoomMonitor/Central/build.sh
```

The S3 project writes to `Central/.build/esp32s3`. Its binary is
`room_console.bin`. Use the generated flash manifest for the S3 only.
The C6 has its own build and partition layout.

After flashing, send one command per line over the S3 USB console and wait
for `END PASS` or `END FAIL` before sending the next one.

```text
ID
CONNECT
READ
SET 1200
READ
DISCONNECT
```

- `ID` prints the running ELF digest, reset reason, SDK and link state.
- `CONNECT` enables automatic reconnection. Each attempt scans for up to
  four seconds, connects for up to five, discovers the characteristic and
  prints one initial reading with `armed=0`. A failed attempt leaves retries
  enabled. The owner waits 0.5, 1, 2, 4, then 8 seconds between attempts.
  USB commands can wait behind an attempt.
- `READ` prints the snapshot and remembers its boot and settings revision for
  **one edit**. `limit=-1` means unknown, `0` disables warnings. `ppm=-1`
  means no sample yet. A positive ppm with `fault=1` is the last good reading.
  `warning=awaiting` means the next conversion will be the first under a changed limit.
  `warning=stale` means the last success was at least 12 seconds old when read.
  `latest` describes the monitor's most recent ordered edit across transports.
- `SET` accepts an unsigned decimal 16-bit value. The monitor accepts zero or
  400–5000 ppm. An attempted write consumes the remembered revision even
  when the request fails. A missing acknowledgement leaves the outcome
  unknown. The console never resends the request. Read again and reconcile.
- `DISCONNECT` cancels automatic retries. Any disconnect discards permission
  to send the next edit. A lost callback deadline, queue overflow or host
  reset restarts the dedicated console. Issue `CONNECT` and `READ` again.

**A disconnected link can still be retrying.** On the [three-board bench](../../OfflineStorage/Endurance/README.md#run-it-on-the-bench) we stopped the monitor and saw `linked=0` on the console. The S3 connected as the next monitor booted. A subsequent `CONNECT` returned only `END PASS`. The [owner](main/central.cpp) skips discovery when already linked. Send `DISCONNECT` and wait for the verdict before a trial that requires a fresh link. If you need a current value, issue `READ` and check its boot, even on a successful link.

To check concurrency, run `READ`, save a different limit from the browser,
then run `SET 1100`. Expect `att=129` and the browser's value on the next
read. Try `SET 399` after that read and expect `att=128`. Restart the C6
between a read and a write. A successful reconnect should print a new boot,
the restored limit and `armed=0`. Confirm the console requires another
explicit read. Record both boards' ELF digests and logs for each run.

## The wire contract

The advertisement has complete name `RoomAir` and service UUID
`84235300-1c7a-4f54-a8fb-818767039b3e`. The single application characteristic
`84235301-1c7a-4f54-a8fb-818767039b3e` supports read and write with response.
Both fit ATT MTU 23. All integers are little endian. See
[ble_wire.hpp](../main/ble_wire.hpp) for the shared byte codec.

| Offset | Read, 20 bytes | Write, 14 bytes |
|---|---|---|
| 0–7 | Boot identifier | Observed boot |
| 8–11 | Settings revision | Observed revision |
| 12–13 | Limit, 65535 if unknown | Requested limit |
| 14–15 | Last ppm, zero if absent | — |
| 16 | Bits 0–4 indicate reading, sensor fault, uncertain storage, default limit, storage fault | — |
| 17 | Warning 0–6 in order unavailable, disabled, normal, pending, active, awaiting, stale | — |
| 18 | Latest 0–6 in order none, saved, rejected, conflict, busy, failed, uncertain | — |
| 19 | Format version 1 | — |

| Console ATT value | This write |
|---|---|
| 0 | Save completed |
| 13 | Invalid length or unreadable request |
| 128 | Invalid limit |
| 129 | Conflict with current boot or revision, or exhausted revision |
| 130 | Another writer owns the store. This request did not enter the edit history |
| 131 | Storage failed before writing |
| 132 | Persistence uncertain. The monitor keeps its previous live value and advances the revision |

The C6 runs one synchronous save in the access callback and logs
`service_us`. The S3 measures `roundtrip_us` through the corresponding GATT
callback. Collect both under simultaneous sampling and uploads to assess
whether that synchronous work fits the latency budget.

## Device results

The [three-board trial](../Trial/Bench.md#which-writer-wins) used an 8 MB XIAO S3 from the LoRa kit. The console used BLE only. It wrote 900 ppm before the monitor had a clock or Wi-Fi connection. The [reconnected console](../Trial/mixed/console.txt) read it back after a reset with `armed=0`. An attempted write before an explicit read stopped locally. The [two-writer client](../Host/README.md#use-the-ble-console-as-the-other-writer) then made both writers use stale versions in turn. The monitor refused both stale edits and rejected 399 ppm.

## Evidence boundary

[The host test](../BleTest/check.cpp) drives the console through simulated
NimBLE callbacks into the monitor's real write adapter and service. It checks
fixed byte vectors, malformed packets, a stale revision after an intervening
web command, contention during a paused save, failures before and during
persistence and the JSON view after a lost acknowledgement. It also exercises
delayed callbacks on a reused handle, the retry ceiling and cancellation. Its clock,
queue, storage and transport are fakes. The device trial adds USB framing, ordinary NVS restarts and coexistence. It does not measure S3 task stack minima or a physical interruption during a flash write.

The local build used ESP-IDF 6.1.1, its bundled NimBLE, Xtensa GCC 15.2.0
(`esp-15.2.0_20251204`), GNU C++26 and GNU C23 with `-Os`, exceptions and RTTI
off. There are no managed components on this peer. The 8 MB S3 build linked
a 410,576 byte application in a 1 MiB app slot. The host checks ran with
Apple Clang 21 at `-O2` and again with AddressSanitizer and UBSan. In a
scratch copy, turning the uncertain ATT reply into success failed the
`SET 1300` assertion. The mutation was confined to the host simulation.

```text
497e277067d41cb9d4ab98ac93c0882717313048bd669216f7e6aa6c38b7578c  room_console.bin
8168109e112d2b7b2cb1b69c8f4c1b8310d87734d884803c8eaa4da02bc16672  room_console.elf
```
