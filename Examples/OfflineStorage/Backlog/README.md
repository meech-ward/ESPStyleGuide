# When the flash queue fills

A sensor can be working normally while the recorder loses every new value. The sampler can even report `archive=queued` for each conversion. That line records a successful handoff to RAM. A later `STORE rejected … reason=full` means there was no space on flash.

Test the two decisions separately. First, protect every previously committed entry when a new reading arrives. Then, after the first confirmed release, admit new readings while the oldest records continue to upload. This [monitor](../../RoomMonitor/main/durable.cpp) keeps one request in flight. A large queue at the start does not guarantee it will ever drain. The receiver must sustain more confirmed releases per second than the sensor produces.

## What happened with all 3,969 slots occupied?

A XIAO ESP32-C6 with SCD40, a second C6 with the round display, an S3 BLE central and a Pi HTTPS recorder ran together. The [firmware manifest](results/images.txt) identifies the ESP-IDF 6.1.1 builds. The monitor used the traced durable profile, size optimization, GNU C++26, exceptions and RTTI off. The sender had one PUT in flight. Every successful response covered one SQLite commit or its identical repeat.

| Observation | Result |
| --- | ---: |
| Synthetic entries verified in the stopped queue | 3,969 |
| Live SCD40 conversions over 57 min 55.441 s | 734 |
| Live readings rejected while full | 1–12 |
| Live readings saved | 13–734 |
| Requests / distinct rows / releases | 4,692 / 4,691 / 4,691 |
| Median send / flash append / flash release | 706.565 / 0.684 / 6.217 ms |
| Longest interval between conversions | 4.939 s |

The first reply was deliberately lost after commit. The second attempt for the same identity returned a receipt with no duplicate row. The recorder had all the original synthetic values about 48 minutes after the first release. Live readings continued to arrive, so the queue reached zero **56 min 29.929 s to 56 min 39.469 s** after that release. These bounds come from neighboring conversions. There are no individual release timestamps.

A zero final depth did not mean complete coverage. The 12 rejected readings were absent from SQLite. All 734 conversions appeared on the display. The [matched client measurements](../Rotation/README.md#what-changes-when-each-pair-counts-once) separate the cost of erasing a sector from the delays seen by HTTP and BLE callers.

Open the [interactive replay](explore.html) locally to move through all 734 conversions and estimate catch-up time at other rates. No server or network is needed. The chart groups events by USB order. At the last preloaded release 607 newer records were pending. One more release in the same group took the count to 606. The calculator uses a constant-rate approximation with the measured sample period and the midpoint of the first-to-last preloaded release interval. [Check the embedded points](explore.py) with `python3 -B Examples/OfflineStorage/Backlog/explore.py`.

Run the [checked capture](results/trial.zip) without hardware. It contains the verified preload confirmation, sensor and display output, receiver events and value export. The full stopped partition was checked separately and stays private.

```sh
lab=Examples/OfflineStorage/Backlog
python3 -B "$lab/trial.py" "$lab/results/trial.zip" --images "$lab/results/images.txt" --check "$lab/results/expected.json"
```

## Try it offline

```sh
./Examples/OfflineStorage/Preload/check.sh
python3 -B -m unittest discover -s Examples/OfflineStorage/Backlog
```

[The host tests](test_capture.py) exercise both console commands and a fake serial run with all 3,969 releases. [The delivery tests](test_report.py) reconstruct the original payloads, insert failures and check what happens when a single observation changes. They need no radio or credentials.

## Exercise a C6

Use the dedicated 4 MB XIAO C6 and SCD40. Begin with an empty ring and a separate test database. This writes thousands of **synthetic** readings, followed by real conversions under a different boot identity. Keep this history out of any live sensor dataset.

1. Build [Preload](../Preload/README.md) and [Room Monitor durable](../Delivery/README.md#run-the-durable-build) with the same public CA. Compare the partition binaries. Confirm the same 256 KiB ring at `0x320000`. Start the [Pi recorder](../../RoomMonitor/Archive/README.md#bring-up-the-private-pi-receiver) with `--lose-first-ack` and the new database.
2. Use the [USB bench](../../Bench/README.md#know-which-board-will-change) to verify the physical sensor board and flash **Preload**. Do not erase the partition. On the Linux USB host use its bench Python environment, a private directory and `umask 077`. Put [bench.py](../../Bench/bench.py), [run.py](../Endurance/run.py), [fill.py](fill.py) and [capture.py](capture.py) together there if it has no checkout.
3. Set `sensor` to the board digest, `preloader` and `monitor` to the respective ELF SHA-256 digests, and `ca` to the public CA path. Use a new nonzero 16-digit lowercase hexadecimal seed per run. The first command checks the reported image and destination before sending the fill request.

```sh
seed=$(python3 -c 'import secrets; print(secrets.token_hex(8))')
python3 -Bu fill.py --id "$sensor" --elf "$preloader" --ca "$ca" --seed "$seed" --log preload
```

4. Require a complete fill with the same boot token and depth 3,969. Flash the durable image without erasing data. If either step fails, preserve the outbox and inspect the cause before another attempt. Run the following command with one private Wi-Fi passphrase line piped to stdin. Use the isolated receiver's IPv4 address and SSID.

```sh
python3 -Bu capture.py --id "$sensor" --elf "$monitor" --receiver "$pi" --ssid "$ssid" --log monitor
```

5. The script resets the C6, checks the boot digest, sets the clock and joins Wi-Fi. It withholds the receiver address until twelve live readings have been rejected. The first reply then goes missing **after commit**. The same synthetic record must get the next receipt. Watch `outbox`, `flash_full` and `sent` on the dashboard or `/api`. The script stops after seven releases at depth zero covering the latest live sample, with a three-hour deadline. Sampling continues. Account for any later saves before changing firmware.

## Reconcile both boots

Make a [consistent SQLite backup](../Delivery/README.md#prepare-the-evidence). In a new directory on the development host keep the two private logs, receiver log and backup. Run from the repository root.

```sh
lab=Examples/OfflineStorage/Backlog
python3 -B "$lab/collect.py" "$raw/preload" "$raw/monitor" "$raw/server" "$raw/readings.db" "$out"
python3 -B "$lab/report.py" "$out" --seed "$seed"
```

[The checker](report.py) reconstructs every synthetic row independently, follows the receipt order across the two boot IDs and matches every retained field to SQLite. A refused live sequence must be absent from the database and can only be refused at full depth. The [ordinary replay](../Delivery/replay.py) still rejects all drops. Release intervals are bounds from adjacent live conversion timestamps in print order. Synthetic timestamps never contribute to the measured sample gaps. A null upper bound means there is no later conversion to time the event against.

For the combined [client timing experiment](../Rotation/README.md), capture the [alternating-timeout panel](../../RoomMonitor/Trial/Bench.md#compare-two-timeout-settings) from its first source selection. Copy the complete `POLL` and `DISPLAY state` rows to `$out/panel.txt` and its single `WIFI READY` identification line to `$out/identity.txt`. Use a manifest with the Preload ELF first, then [images.py](../../RoomMonitor/images.py) output for the traced monitor, timing panel and central. The [trial checker](trial.py) requires a live display of both rejected and saved readings as well as the subsequent full drain.

```sh
python3 -B "$lab/trial.py" backlog.zip --images images.txt --pack "$out" > backlog.json
python3 -B "$lab/trial.py" backlog.zip --images images.txt --check backlog.json
```

This shortens fixture setup. It does not model five hours of power draw, wear over a device lifetime or survival of a physical power cut.

## Which readings reached the round display?

The [panel replay](panel_history.py) matched CO₂, temperature and humidity by boot and sequence. **All 734 sensor readings appeared live**, including all 12 rejected by flash and all 722 admitted. A live display alone cannot confirm archival. The trace records what the panel firmware rendered.

| Polls | What the panel recorded |
| --- | --- |
| 1–2,766 | Three isolated `OFFLINE` requests. The next poll returned to `LIVE` each time. Poll 20 retained sequence 6 and poll 21 showed 6 live again. After 2,144 and 2,352, the panel advanced from 568 to 569 and 623 to 624. |
| 2,767–2,771 | Five consecutive `OFFLINE` requests retained sequence 734 at 423 ppm. The final redraw showed an age of 15 seconds. The capture ended before any further live reply. |

Within the first window each timeout had 1,383 polls. All three failures used 1,200 ms. Two successes at the longer setting took 1,999 and 1,764 ms overall. Total request time cannot establish which I/O operation needed the extra time.

The [balanced comparison](results/expected.json) ends at 2,768. The last three polls form an incomplete block, so counting only complete blocks splits the final failure run. Replay all 2,771 polls and count the 33 redraws separately. The logs lack a shared timestamp for the subsequent reflash, so the cause of the last five failures remains open.

```sh
lab=Examples/OfflineStorage/Backlog
python3 -B "$lab/panel_history.py" "$lab/results/trial.zip" --images "$lab/results/images.txt"
```
