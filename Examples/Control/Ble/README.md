# A BLE command with a deadline

Use a bare **C6** to control its own LED. An **8 MB S3 Sense** or **16 MB S3 Plus** sends commands, reads back the C6 pad and times each ATT response. The Sense camera assembly can stay fitted. This firmware leaves the camera and microphone idle. No phone, Wi-Fi, motor or other accessory is needed. This is a local lab exercise with an open GATT characteristic. Keep external outputs disconnected.

[Control model](../control.hpp) · [C6 peripheral](main/peripheral.cpp) · [S3 central](main/central.cpp) · [Service](main/bench.hpp) · [Wire format](main/wire.hpp)

The [BLE sensor subscriber](../../AirBle/README.md) uses the same [startup and console](main/main.cpp) with [role functions](main/role.hpp). It automatically watches a publisher across disconnects. This command fixture keeps its explicit CHECK and HOLD runs.

After sharing startup, the rebuilt [C6 and 8 MB Sense](results-air-check.txt) passed three more checks across six connections. The C6 had the SCD40 still wired on D4/D5. The LED example did not initialize the sensor. All 18 accepted and 15 refused writes matched expectations. All three expiries were 252 ms. Reproduce the replay from the root with `python3 -B Examples/Control/Ble/session.py replay --runs 3 Examples/Control/Ble/results-air-check.txt`.

## Build and run

From the workspace root with the current stable SDK active, run these checks. They leave hardware untouched.

```sh
./check.sh latest
./Examples/Control/check.sh
./Examples/Control/Ble/build.sh esp32c6
./check.sh ble sense     # 8 MB central, .build/esp32s3-sense
./check.sh ble esp32s3   # 16 MB central, .build/esp32s3
```

The images share a filename. Verify each physical board, USB identity and flash size, then explicitly flash the matching directory under `Examples/Control/Ble/.build/`. The C6 peripheral requires a 4 MB C6 and the central requires the matching S3 profile. **Update both ends together.** The original two-byte writes and the current five-byte writes are incompatible. Both use the native USB Serial/JTAG console at 115200 baud. Keep both consoles open.

1. Send `HELLO` to the C6. Copy the eight lowercase hexadecimal digits after `id=`. This name changes at each C6 boot.
2. On the S3, send `CHECK 0123abcd` with those digits substituted. End each command with a newline. Wait for `END PASS` or `END FAIL`. Repeat with the same name for additional runs.
3. Send `HELLO` again to the C6. Check the `LED` line and both boards' memory reports. On an unexpected event or timeout, the S3 reports the failed stage, ends the run and restarts to clear outstanding procedures. Check the C6 identity before retrying.

One check establishes two connections. The S3 matches both a dedicated 128-bit service and the name obtained over USB. The name is public and only distinguishes test peers. Use these images on a dedicated bench. The [C6 pinout](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/#hardware-overview) uses GPIO3 and GPIO14 low for the onboard antenna. GPIO15 drives the [active-low user LED](https://doc.riot-os.org/boards/seeedstudio-xiao-esp32c6/). The C6 enables input on that pad to observe the logic level. A pad reading cannot verify light emission.

## Optional 8 MB Sense bench controls

The ordinary Sense and Plus images run fixed checks. For a peer that stays connected across commands, use `./check.sh ble bench` and flash `Examples/Control/Ble/.build/esp32s3-bench` to the verified 8 MB Sense. It uses the same dial service, five-byte request and seven-byte read. `HELLO` still identifies the board as `sense`. Compare its ELF digest with this build before starting. Only this extra profile uses the [numeric parser](../Wifi/main/commands.hpp).

On ESP-IDF 6.1.1 with GCC 15.2.0 and `-Os`, the bench application measured 414,304 bytes, 1,200 bytes above the earlier Sense image. Two separate builds matched byte for byte. The ELF SHA-256 was `d027c2fedb1f9e9c59e08622828b4ad805c0f70b6b7ed62f4e43eba2b71d8b98`. The [combined experiment](../../ConnectedLight/Bench/experiment.py) drives this fixture alongside its HTTP and WebSocket observations.

Send one newline-terminated command at a time. Wait for `END PASS` after each operation below. A malformed command or wrong state prints `END FAIL` and leaves the link unchanged. A timeout or unexpected ATT result fails the run and restarts the fixture. Use the C6's eight lowercase hexadecimal digits in place of `0123abcd`.

| Command | When | What the Sense verifies |
| --- | --- | --- |
| `CUT 0123abcd` | Idle | Connect, write sequence 1 at 75%, wait for ATT acceptance and terminate immediately. Wait for the local disconnect. |
| `LINK 0123abcd` | Idle | Connect and discover the dial, then keep this connection for the next command. |
| `WRITE 1 75 0` | Linked | Write sequence 1 and 75%, expecting ATT success. The last number is the expected error code in decimal. For example, `WRITE 1 0 128` expects an old-sequence refusal. |
| `READ 75` | Linked | Check the applied value and on/off indication. Print the peripheral counters. |
| `LEAVE` | Linked | Terminate locally, consume the disconnect and print `LEFT`. |
| `GONE` | Linked | After a deliberate remote interruption, wait up to five seconds for the disconnect, consume it and print the reason. A new LINK can use the same Sense boot. |

`WRITE` accepts a 32-bit unsigned sequence and a value from −100 through 155, the entire byte after adding 100. This lets a test deliberately send 101 and expect the range error 129. On the [desk sign](../../ConnectedLight/main/sign.hpp), keep the same link, send `WRITE 1 75 131` while the rival holds the claim and retry `WRITE 1 75 0` after its 500 ms lease expires. Confirm the owner separately over HTTP. The seven-byte read cannot distinguish an accepted zero from no current command.

`CUT` issues no read or zero between the accepted write and disconnect. Its time spans the local write request until the Sense task receives the local disconnect event, including the ATT response and console output. On the C6, independently require a new disconnect, one additional active cutoff, no extra expiry and the output off. For [ConnectedLight](../../ConnectedLight/README.md), check HTTP state before allowing another WebSocket to acquire control. The Sense cannot establish the remote cutoff from its own timing alone.

The [ConnectedLight timing profile](../../ConnectedLight/main/ble.cpp) has a test hook for one NimBLE host reset per C6 boot. On a fresh LINK, send `WRITE 77 73 0` and wait for the ATT response. Send `GONE` before any new operation. The disconnect reason alone cannot identify which controller event caused it. Check the peripheral's own reset and resynchronization evidence, then issue `LINK` and require a successful read or write on the new connection.

Run `SANITIZE=1 ./Examples/Control/Ble/CentralTest/check.sh` to exercise the [central against scripted callbacks](CentralTest/check.cpp). It runs 1,000 cycles, each with a cutoff, a remote departure and a final local departure. All 3,000 sessions reuse handle 3 and attribute 7 on one simulated boot. Half of the remote departures queue before GONE and the other half arrive during its wait. This tests command ordering and the four-slot reply queue. The host supplies the ATT decisions and advances no radio clock.

## What one check proves

- Write a malformed payload, then a valid positive command. Reject duplicate and reversed sequences and a value above 100. Read back the original value and pin. Reuse the sequence of the rejected value to request zero and check the LED turns off.
- Accept a negative value, reject a duplicate partway through the 250 ms lifetime, and stop sending. The C6's independent 5 ms timer must turn off the LED. Require one expiry, a final age of 250–280 ms and an off pad after the pause. The tolerance is a test threshold. It gives no worst-case scheduling guarantee.
- Apply a new nonzero command, disconnect deliberately and reconnect. Require a new disconnect and one additional cutoff, with no extra expiry. Restart sequencing at one, observe the new value, send zero and disconnect while off.

The S3 runs one GATT operation at a time. Its NimBLE callbacks copy results into four queue slots and never retain the borrowed packets. The C6 NimBLE host owns the [same model as the portable test](../control.hpp). Only its LED state and counters are shared with the periodic timer and console. A short critical section serializes those updates. The lifetime begins at entry to the write callback. It excludes delay before receipt. A delayed disconnect event and an expired command are different cases.

## Wire format and measurements

A [five-byte write](main/wire.hpp) carries a positive, increasing 32-bit sequence in little-endian order followed by a signed percentage encoded by adding 100. Three extra bytes per request keep late requests distinguishable from fresh ones after number 255. Every nonzero value turns the LED on. Use a new connection before sequence rollover. A successful write means the GPIO call completed. ATT errors 0x0d, 0x80, 0x81 and 0x82 represent malformed length, old sequence, invalid percentage and stale request. The seven readback octets hold the encoded applied value, observed on/off, three counters (disconnects, active cutoffs and expiries, modulo 256), then the last expiry age in milliseconds, little-endian.

`roundtrip_us` measures a complete write request and response on the S3, including rejected writes. `last_age_ms` measures the C6 interval to the timer's off decision with millisecond resolution. Each board reports internal byte-addressable free heap, historical minimum and largest block in bytes. The two stack readings are minimum remaining bytes since boot for the main task and the NimBLE host. These tests do not measure optical timing, radio loss supervision time or a physical actuator.

## Repeat over SSH or replay offline

After separately flashing the pair, run [the session script](session.py) from the workspace root. Pass the two USB digests from the [bench tool](../../Bench/bench.py) and the SSH destination used for that tool. The runner verifies the reported role and local ELF for each board, reads the peripheral name, and requests one check at a time. It sends no flash commands.

```sh
set -o pipefail
python3 Examples/Control/Ble/session.py run --host "$BENCH_HOST" \
    --c6 "$C6" --plus "$PLUS" --runs 10 | tee ble-session.txt
python3 Examples/Control/Ble/session.py replay --runs 10 ble-session.txt
# With the Sense as central, exercise the longer sequence.
python3 Examples/Control/Ble/session.py run --host "$BENCH_HOST" \
    --c6 "$C6" --sense "$SENSE" --hold | tee ble-hold.txt
python3 Examples/Control/Ble/session.py replay --hold ble-hold.txt
```

Replay only needs Python and the transcript. It verifies the ATT results, readbacks, transitions in the modulo counters, expiry ages and the requested number of complete checks. It reports accepted write latency separately from rejected writes.

## S3 restart while the LED is on

The additional `DROP 0123abcd` command deliberately restarts the S3. Use the C6's current name. It starts a fresh session, writes 75, checks the active pad and prints `DROP restarting`. After 30 ms it calls `esp_restart()` without a zero or an application disconnect. The requested BLE supervision timeout is two seconds.

Use both USB consoles in one local process for this timing test. A separate SSH connection for each query adds uncontrolled delay. On a USB host with pyserial, open the verified ports at 115200 and use newline-terminated commands. Read a complete line before parsing it.

1. Send `HELLO` to both boards, verify their images and save the C6 name and baseline `LED` counters.
2. Send `DROP <name>` to the S3. Require a successful write and readback of `percent=75 on=1`. Start a monotonic clock as soon as the `DROP restarting` line arrives.
3. After 350 ms, send `HELLO` to the C6. On receiving the complete `LED` response, save the time. Require an off pad, one additional expiry and unchanged disconnect and cutoff counts.
4. Wait 2.6 seconds from that first observation. Repeat the C6 query and timestamp. Require one new disconnect and the same expiry and cutoff counts. Compare counters modulo 256.
5. Reopen the S3 console by verified USB identity if it reenumerated. Query `HELLO` before repeating the trial. End the batch with a normal `CHECK` to verify reconnect and control.

If the disconnect count already increased at the first observation, the sample cannot establish that the timer acted first. This tests a software restart on the peer. Removing power or inducing interference would require separate testing.

## Physical results on 14 December 2026

### Five-byte writes on the 8 MB Sense

The [five checks](results-sense-run.txt) established ten connections, accepted 30 writes and rejected 25 as intended. Median accepted round trip was 27,856 µs and the C6 recorded five expiries at 252 ms. The C6 image measured 563,008 bytes. The Sense and Plus central images measured 413,104 bytes each.

The [16 MB Plus](results-plus-run.txt) repeated three checks on the updated protocol. The C6 recorded three expiries at 252 ms. The 18 accepted writes took 27,684–28,155 µs and the 15 intended rejections matched the expected ATT responses.

In [one continuous connection](results-sense-hold.txt), `HOLD <name>` sent 300 nonzero commands at a nominal 100 ms interval and an explicit zero. After number 256 the receiver rejected both 255 and 1. All 301 intended writes succeeded, the pad returned to off, and no expiry occurred. Median ATT response was 24,006 µs and maximum was 44,035 µs. No hard real-time bound follows from this run.

In [three abrupt Sense restarts](results-sense-drop.txt), the C6 expired at 252, 250 and 252 ms. At the first USB observations (362–363 ms) the pad was off and disconnect counts were unchanged. Each later observation at 2,962 ms saw one more disconnect. A final two-connection check passed.

### Original two-byte captures

The [first session](results.txt) used the Steam Deck hub, 4 MB XIAO C6 and 16 MB XIAO S3 Plus. Both images used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI disabled, 160 MHz CPU, DIO 40 MHz flash, one NimBLE connection and no PSRAM. The two images measured 562,864 bytes (C6) and 409,520 bytes (Plus). The Plus image gained the optional restart command after this first session. The transcript keeps the ELF hashes and omits the transient BLE name.

Run `python3 Examples/Control/Ble/session.py replay --legacy --runs 10 Examples/Control/Ble/results.txt` offline.

| Observation | First ten checks |
| --- | --- |
| Link | 20 connections, including ten reconnects after an active cutoff |
| ATT responses | Six accepted writes and five deliberate rejections per check |
| Accepted writes, submit through response on Plus | Median 28,037 µs, range 27,651–43,298 µs |
| Local expiry on C6 | Ten expiries at 250 ms as reported by the millisecond clock |
| GPIO | Nine successful pad and value checks per run |
| C6 internal heap | 392,020 bytes before, 391,992 after, 388,680 minimum |
| Plus internal heap | 286,608 bytes before, 286,304 after every check, 286,272 minimum |
| Minimum main / host stack remaining | 4,864 / 4,104 bytes on C6, 4,440 / 3,096 on Plus |

The timing decision is local. The Plus can confirm acknowledgement and read the pad on request. The C6 enforces expiry without new messages and counts that path separately from a disconnect. For a different connection interval, traffic pattern or task load, rerun both timing measurements.

### Three interruptions and a recovery check

The [second recording](results-abrupt.txt) keeps all three trials and the final successful check. The Plus image now measured 412,480 bytes. The C6 image stayed unchanged. Times in the second and third columns come from the USB host clock after the Plus's `DROP restarting` marker. The expiry age is from the C6 clock starting at command receipt.

| Trial | First USB observation | Second USB observation | C6 expiry age |
| --- | --- | --- | --- |
| 1 | 354 ms | 2,959 ms | 254 ms |
| 2 | 354 ms | 2,959 ms | 254 ms |
| 3 | 355 ms | 2,959 ms | 250 ms |

In every trial the C6 reported the LED off at the first observation, with one more expiry and no additional disconnect. Only the later observation showed the new disconnect. These observations bracket disconnect detection. They do not timestamp that event. The active cutoff counter stayed at ten through all three trials. The final ordinary check exercised both connections again and recorded a 251 ms expiry.

Run `python3 -B Examples/Control/Ble/test_session.py` to check the archived recordings and exercise incomplete and damaged inputs.
