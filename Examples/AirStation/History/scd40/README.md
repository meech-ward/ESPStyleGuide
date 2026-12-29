# Two C6 boards and one SCD40

[Interactive history](../viewer/scd40.html) · [USB readings](../../results-scd40.txt) · [Panel log](display.txt) · [Offline replay](../check_paired.py)

**14 December 2026.** A XIAO ESP32-C6 sampled the SCD40. A second C6 with the round display read `/latest` over HTTP. On the same test network a Raspberry Pi stored the ordered readings in SQLite over a WebSocket. The two readers have different jobs. The panel can take the freshest reading immediately. The sender keeps each queued reading until the recorder acknowledges it.

| Experiment | Sequences | Stored on Pi | What happened |
| --- | --- | --- | --- |
| [First batch](normal.txt) | 1–12 | 12 | The Pi saved reading 1 and closed the connection before ACK. The retry matched all four fields, including the timestamp. |
| [Receiver paused](outage.txt) | 13–22 | 6 | The Pi repeated the lost acknowledgement and waited until all ten readings had been offered. Only 13–18 fit in the six slots. |
| [Recovery](recovery.txt) | 23–28 | 6 | Same boot and database. The Pi recorded the next six without a gap. |

The sender counted four drops. Sequences 19–22 appear in the HTTP observations and the [SPI panel log](display.txt). The history leaves them blank. An HTTP response is evidence of a live value, never a receipt for a database write. A saved but unacknowledged row still uses a slot on the sender. The SQLite retry key here is the pair of boot and sequence in a database dedicated to one sender.

The panel software observed all 28 IDs in 137 polls. It marked sequence 12 stale, returned to LIVE with 13 and marked 28 stale at 12 seconds. Its serial output reports IDs, age and draw completion. The boot annotation comes from the paired receiver session. The operator later confirmed the monitor looked correct. A [separate app](../../../AirDisplay/README.md#guided-touch-and-color-check) checked color order and touch. Individual on-screen measurements were not transcribed. See the [startup probes](../../../AirDisplay/README.md#round-screen-on-the-deck).

## Longer run and Wi-Fi disconnect

The [next 66 readings](../viewer/scd40-followup.html) used the same boot. In the [60-reading run](soak.txt), the first and last timestamps were 279.780 seconds apart. The 59 intervals ranged from 4.622 to 4.916 s. All 60 reached SQLite, including a retry after a lost acknowledgement. The recorder finished empty with zero drops.

In a separate [six-reading run](drop.txt), the Pi disconnected after reading 89 without acknowledging it. The [sender USB log](drop-usb.txt) shows the requested Wi-Fi drop, a disconnect and a lease on rejoin. The log contains only the three application Wi-Fi events with the address removed. The receiver waited 12 seconds before reconnecting. Three readings were queued by then, the first matched all the fields observed before the disconnect and the boot token had stayed the same. All six were saved. The receiver wait includes time after the Wi-Fi rejoin.

The [panel excerpt](drop-panel.txt) covers polls 380–414. An HTTP timeout on poll 388 left sequence 88 visible to the renderer as OFFLINE. Poll 389 recovered with 89. Every ID through 94 reached the panel code and 94 became STALE. The test confirms sampling across a disconnect. It cannot establish survival across power loss because the queue lives in RAM.

## Replay without hardware

From the workspace root run `python3 -B Examples/AirStation/History/check_paired.py`. It checks the firmware digests, replays SQLite commits and retries in scratch databases, reconstructs the chart from recorder items and compares sequence coverage with the display. The full `./check.sh` also tests deliberately damaged transcripts and [USB reset recovery](../../results-scd40-restart.txt).

## Run on an isolated bench

1. Follow [AirStation wiring](../../README.md#bench-setup) with power removed. The sensor board uses D4 and D5. The separate [display board](../../../AirDisplay/README.md#choose-a-profile) needs neither a battery nor an SD card. Both C6s had 4 MB flash. Identify each USB port independently.
2. Build `./check.sh wifi sensor` and `./check.sh display panel`. Use [the bench runner](../../../Bench/README.md#start-a-wi-fi-example) to flash and join the first C6 with `Examples/Control/Wifi/.build/esp32c6-sensor` and the second with `Examples/AirDisplay/.build/esp32c6-panel`. These builds use plaintext on a dedicated network. Keep credentials and device addresses out of published files.
3. On the Pi put [exercise.py](../../../Control/Wifi/exercise.py) and [sensor_trial.py](../../../Control/Wifi/sensor_trial.py) together. Set `IP` to the sensor's address. On a fresh boot run `python3 exercise.py "$IP" --probe`. Confirm `source=scd4x`, no pending batch and an empty snapshot. Set `BOOT` to its boot token. Use a fresh database. Only one WebSocket controller should be active.
4. Send `SOURCE <sensor IPv4>` on the display USB console. Start recording at the ready line. Wait for WAITING and run the first command below. Wait for STALE on sequence 12 before the second command. Keep the display connected throughout and wait for STALE on 28 after the third.

```sh
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db trial.sqlite --count 12
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db trial.sqlite --outage
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db trial.sqlite --count 6
```

Save each command's output separately. To produce [a new chart](../viewer/README.md), copy the closed SQLite file to the build host and run the following from the workspace root.

```sh
python3 Examples/AirStation/History/viewer/report.py trial.sqlite --boot "$BOOT" \
    --first 1 --count 28 --recovery-start 23 --source scd4x -o report.html
```

For the longer test keep both devices powered, copy [drop_trial.py](../../../Control/Wifi/drop_trial.py) beside the other scripts and run the next two commands in order. Wait for the display to mark 88 stale before the second command. At `DROP NOW` send `DROP` once over **the sensor C6’s USB console**. Keep its disconnect and rejoin messages separately. Confirm the same lease before the Pi reconnects. A WebSocket reconnection by itself does not prove the radio disconnected.

```sh
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db trial.sqlite --count 60
python3 -Bu drop_trial.py "$IP" --expected-boot "$BOOT" --db trial.sqlite
```

For the follow-up chart use `--first 29 --count 66 --source scd4x` and omit `--recovery-start`. Replaying the archived files also checks the original boot, order of batches, previously observed HTTP values, controller changes and displayed states. A new recording can have different digests, timings and poll counts. Use the individual scripts with `--replay FILE` for a new receiver transcript.

## Build and resource measurements

Both images used ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off. The sensor image with [driver 0.3.0](../../main/idf_component.yml) was 952,480 bytes. The fitted panel image was 1,063,376 bytes. The capture headers identify the flashed ELF files.

The six-slot sender reported 272 bytes for its FIFO. The lowest free heap reported during the first three trials was 291,500 bytes. Task stack high-water marks reached 4,156 bytes free for HTTP, 4,960 for sampling and 2,688 for the monitor. These are observations for this workload. Measure again after adding transport encryption or other work.
