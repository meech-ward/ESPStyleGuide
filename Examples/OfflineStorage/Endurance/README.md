# Does a live reading wait for the archive?

The SCD40 produces a reading roughly every five seconds. During a Wi-Fi outage the C6 can still publish a new reading over BLE and append it to flash. The round display must keep aging the last value it saw. After Wi-Fi returns the display wants the latest conversion, while the recorder needs the oldest unconfirmed one.

This experiment observes all three behaviors together. The [shorter delivery trials](../Delivery/README.md) cover restarts and refusals. This one keeps the same monitor boot and the same sensor, panel and BLE client for twelve hours.

## Twelve hours on the bench

[Explore the two recoveries offline](explore.html) · [Replay the six evidence files](results/trial.zip) · [Check the results](results/expected.json) · [Compare free heap](Trends.md)

**All 9,112 SCD40 readings reached the Pi.** The 4 MB XIAO C6 acquired, saved and released each one during a single boot lasting 43,202.230 seconds between the first and last conversions. The Pi withheld the first receipt after committing. Of 9,113 sends, 9,112 returned a matching acknowledgement and one failed at transport. SQLite contained exactly one copy of every sequence from 1 to 9,112. The peak pending count was 127 of 3,969. This tests repeated outages with spare capacity. See [a full queue](../Backlog/README.md) for the opposite condition.

The monitor left Wi-Fi twelve times on command. Ten short interruptions fit between successive conversions. During each long hold the C6 acquired and saved **127** new readings. The display retained the last value it had seen, then jumped to the current one. The uploader continued from the oldest unconfirmed identity.

| Hour | Disconnect after | Last live before | First live after | Empty queue at | Lease to empty |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 14 | 13 | 141 | 164 | 104.301–113.840 s |
| 7 | 4,569 | 4,568 | 4,696 | 4,718 | 99.410–109.209 s |

Both retained views reached 607 seconds old. The other three conversions missing from the display were 3,810, 5,329 and 6,847. Each coincided with a short disconnect trigger. The two long gaps were **14–140 and 4,569–4,695**. Each starts at a reading already confirmed by the recorder and ends before the last offline conversion. The number skipped happens to equal the number acquired offline. Their identities differ.

- **Round display C6.** The firmware reported 8,855 distinct live readings over 34,862 view rows. No poll number went missing or restarted. In 13 windows between interruptions, 183 of 33,096 first views per poll indicated offline. At most two consecutive polls did so and all 182 runs returned to live within their window. One failed GET is weak evidence about the station link.
- **8 MB S3 console.** All 1,438 explicit BLE reads matched the monitor within their USB windows. Nine spanned a conversion. Round-trip median was 37.31 ms, p95 68.60 ms and maximum 92.13 ms. Twenty successful reads fell entirely inside each hold. None fell entirely inside the short outages. The S3 reconnected automatically before the first conversion. The subsequent `CONNECT` returned only a verdict. The first explicit read confirmed the boot before the first hold. [How to start from an idle console](../../RoomMonitor/Central/README.md#build-and-exercise).
- **Sampler C6.** Across 9,111 gaps, the median was 4.631 s and the maximum was 4.941 s. The task stack low points in bytes were 4,020 for sampling, 2,828 for storage, 4,068 for upload and 3,084 for the station. A [separate heap comparison](Trends.md) pairs 324 minutes six hours apart.

| Operation | Calls | Median | p95 | Longest |
| --- | ---: | ---: | ---: | ---: |
| Local save | 9,112 | 0.683 ms | 1.574 ms | 71.978 ms |
| Local release | 9,112 | 6.186 ms | 10.466 ms | 20.876 ms |
| HTTPS send | 9,113 | 686.183 ms | 820.777 ms | 2,661.819 ms |

The [paced flash experiment](../Pacing/README.md) explains why idle time between calls matters. These timings belong to [these builds](results/images.txt) on one bench. A full sensor queue, sudden power loss, long-term flash wear and radio range are separate questions. The panel trace represents firmware views, without independent observation of the pixels.

## What to look for

- A real SCD40 conversion, a successful append, an HTTPS receipt and a local release are separate events. [Replay](../Delivery/replay.py) matches the complete FIFO history to the Pi's commit log and exported SQLite values. A second request for the same committed identity can be normal after the recorder withholds the first reply.
- The [monitor driver](run.py) requests a disconnect at the first empty release at least one minute into each hour. Hours one and seven use `HOLD`, deferring Wi-Fi retry for 600 seconds. Ten `DROP` requests allow immediate retry. Only the sensor board disconnects. Both commands return the same confirmation, so the [report](report.py) also checks observed disconnects, new leases, elapsed intervals and subsequent releases.
- The [display check](panel.py) matches boot, sequence, ppm, temperature and humidity on each redraw. The retained reading may precede the last upload. After a long hold the panel may skip an entire queue of old readings. A panel row records the view selected by firmware. It cannot establish optical quality.
- The [BLE check](ble.py) brackets each explicit read with counts of complete sensor USB lines on the same Linux host. The GATT value has no sample number. A matching value and warning within that bracket establish consistency. Repeated values can make the exact sample ambiguous. The USB host requests an S3 read about every 30 seconds. A brief outage can fall entirely between reads.
- The sampler prints the running minimum of free internal heap. A falling minimum can reflect one transient allocation. Compare it with current free heap from `STATUS`, requested roughly once a minute after an empty release. The report gives polls expected, replies observed and first and last hour distributions. The station's stack value is a low point in bytes. These observations cover a particular load and sampling phase. [Match minutes after recovery](Trends.md) to compare current free heap six hours apart and see how many replies could be paired.

To look for short display interruptions between planned disconnects, use `between_outages`. Each window starts at the first live poll carrying a conversion newer than the previous catch-up release and ends at the last live poll before the next trigger sequence. At the outer boundaries use the available live polls. Count only the first view per poll and break consecutive runs at any gap in numbering. This selects interior observations and omits failures at uncertain edges. A poll failure alone cannot establish whether the monitor lost its Wi-Fi connection.

The report uses conversion timestamps either side of USB events to bracket elapsed times. It assumes print order. It reports short gaps as intervals that can start at zero. The interval between Wi-Fi loss and the next lease includes rejoining. A send can block longer than a flash write. Compare each operation separately, including the slowest and the 95th percentile.

## Exercise the analysis on a laptop

From the repository root, use Python 3.9 or later on macOS or Linux.

```sh
lab=Examples/OfflineStorage/Endurance
python3 -B -m unittest discover -s "$lab"
python3 -B "$lab/trial.py" "$lab/results/trial.zip" --check "$lab/results/expected.json"
python3 -B "$lab/trends.py" "$lab/results/trial.zip" --check "$lab/results/trends.json"
python3 -B "$lab/explore.py"
python3 -B Examples/OfflineStorage/Endurance/report.py Examples/OfflineStorage/Delivery/results/long
python3 -B Examples/OfflineStorage/Endurance/panel.py Examples/OfflineStorage/Delivery/results/long
```

The tests drive a fake serial port through a synthetic 8,641-conversion schedule and check partial lines, bad observations, missing confirmations and the archive round trip. The archive, trends and page commands check the full measured run. The last two commands replay a shorter **measured** interruption. Use `explore.py --refresh` only to regenerate the page from a verified archive and matching summaries.

## Run it on the bench

Use the [durable build and isolated Pi recorder](../Delivery/README.md#run-the-durable-build), the [trace display](../../AirDisplay/README.md) and the [8 MB S3 console](../../RoomMonitor/Central/README.md). Set a fixed positive warning limit, leave it unchanged and start the BLE console disconnected. Use a single RoomAir peripheral on this trusted bench. Run the recorder with `--lose-first-ack` against a persistent database. Keep power, the USB host and services up beyond the final drain. Use persistent, private storage for receiver identity and commit logs as well as SQLite. The [interrupted attempt](../Snapshot/README.md#what-a-receiver-change-looked-like) illustrates what a database backup alone cannot tell you. This is an operating-time test. It does not measure flash life or simulate a supply failure.

1. Verify the physical boards and [build digests](results/images.txt). Check that the ring starts empty. A monitor left waiting for the clock can already be saving readings. If needed, provision it and drain the existing history before another reset.
2. On the Linux [USB host](../../Bench/README.md), use the bench Python environment. Copy `bench.py` beside `run.py`, [arm_panel.py](arm_panel.py) and [read_ble.py](read_ble.py) if that host lacks the checkout. Use a new private directory, `umask 077` and independent terminal sessions that survive an SSH disconnect. Substitute the three USB digests, verified ELF hashes and private addresses. The first two commands reset the corresponding boards. Pipe the isolated Wi-Fi passphrase to each on stdin. Keep it out of command arguments, shell history and logs.
3. **Start the panel first.** Wait for `ARMED` after its lease and station status. Send `DISCONNECT` on the S3 even if `ID` already shows `linked=0`. Wait for `END PASS`. Put the panel's `WIFI READY` and console's disconnected `ID` rows in that order in a private `identities.txt`. Start the monitor within ten minutes. Its log must be a new path. The panel reader selects the address from the complete lease line after seeing the monitor boot and HTTP startup, then requires `LIVE` from that boot within 35 seconds. Keep its USB session open.
4. After the monitor begins sampling, issue `CONNECT` on the S3, wait for `END PASS`, then check the monitor boot on an explicit `READ`. Wait for its verdict, release that USB session and start the BLE reader. Leave the monitor log intact. The S3 reader uses its line numbers. Each reader holds only its own board lock.

```sh
# Terminal 1. Supply the private join line on stdin.
python3 -Bu arm_panel.py --id "$display" --elf "$panel_elf" --ssid "$ssid" --monitor monitor --log panel
# Terminal 2. Supply the private join line again after ARMED.
python3 -Bu run.py --id "$sensor" --elf "$elf" --receiver "$pi" --ssid "$ssid" --log monitor
# Terminal 3. The S3 is already connected.
python3 -Bu read_ble.py --id "$console" --monitor monitor --log console
```

An already joined display can use [read_panel.py](read_panel.py) with `--id`, `--source` and `--log` for a shorter capture. A pilot recorded an offline screen with sequence zero through the first hold. It could show recovery but could never establish that the display retained a reading. Require an early live observation before committing to a long trial. With a supervisor, pass `--complete` to `arm_panel.py` with a fresh marker path to create only after the monitor reports its final drain.

A successful capture spans at least twelve hours from first to last conversion and ends on a release at depth zero covering the latest reading. The S3 disconnects shortly before that. The panel logger has twenty extra minutes. The firmware keeps sampling after a host process exits. Account for any further pending work before reflashing. If the monitor restarts or a capture fails, preserve the partial logs and outbox.

## Check progress without resetting a board

After the first long hold and drain, copy the private logs to a fresh directory. Copy the monitor first, then both observers, the Pi commit log and a [SQLite backup](../Delivery/README.md#prepare-the-evidence). Keep the original files open for their writers. A copy of a live database file can miss transactions. Never reset the monitor to read progress.

```sh
python3 -B Examples/OfflineStorage/Endurance/checkpoint.py \
    "$raw/monitor" "$raw/server" "$raw/readings.db" "$raw/panel" "$raw/console"
```

[The checkpoint](checkpoint.py) checks one **partial** interval ending on the latest complete station status immediately after a release covering the newest conversion at depth zero. It replays the sender, receiver, display and complete BLE exchanges within that interval. No S3 disconnect is needed yet. The final check below still requires one.

Compare `verified_through` with `latest_seen`. During another outage the two can be far apart. Check the last live display sequence and the latest conversion at the last BLE command completion for stalled observers. The trailing line counts and partial bytes identify work beyond the checked interval. Keep the complete capture, including any failures. A checkpoint cannot authorize erasing the outbox or certify the rest of the run.

## Compare the three observers

Bring the private logs and a [consistent SQLite backup](../Delivery/README.md#prepare-the-evidence) to the build host. Keep the source log, network addresses, credentials and raw database outside the repository. From the repository root, point `raw` at that private directory and `out` at a new directory. The private server log is named `server` here.

```sh
lab=Examples/OfflineStorage
python3 -B "$lab/Delivery/export.py" "$raw/monitor" "$raw/server" "$raw/readings.db" "$out"
python3 -B "$lab/Endurance/panel.py" "$out" --hours 12 --extract "$raw/panel"
cp "$raw/console" "$out/console.txt"
cp "$raw/identities.txt" "$out/identities.txt"
python3 -B "$lab/Endurance/trial.py" "$raw/trial.zip" --pack "$out" > "$raw/summary.json"
python3 -B "$lab/Endurance/trial.py" "$raw/trial.zip" --check "$raw/summary.json"
```

The [archive tool](trial.py) accepts the recorded image set and six specific evidence files. A new build or different panel profile needs its own image record. For individual observations, run `report.py`, `panel.py` or `ble.py` on the export directory. Add `--hours 12` to require the schedule. Keep any real readings private unless suitable for the intended audience.
