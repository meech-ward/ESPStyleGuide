# Can a storage task delay a radio client?

Separate tasks keep a slow network operation out of the sensor code. They still share a CPU and flash. Here we compare the duration of a successful append that includes a sector erase with an ordinary append three conversions later. We also measure the callers on either side of the C6. A short edit callback can follow a long wait for a BLE request to reach it.

## Run the observers

Use the [full queue test](../Backlog/README.md). Change only the monitor build to `durable-trace`. Use its ELF digest during capture. The additional logging is behind a build switch. The application records start and end microseconds for each successful append, including queue bookkeeping, and the change in the ring's erase counter. The timestamp interval covers the whole operation. Other tasks can run inside it.

```sh
./Examples/RoomMonitor/build.sh "$ca" durable-trace
python3 -B Examples/RoomMonitor/frames.py --durable-trace
python3 -B Examples/RoomMonitor/images.py "$ca" --monitor durable-trace --panel-timing
```

On the Linux USB host, add [trace.py](trace.py) and [console.py](console.py) beside the full-queue scripts. Use a new private directory. Start with the S3 central disconnected. Run each observer in a separate terminal. Supply the isolated join secret on stdin to the first command.

```sh
python3 -Bu trace.py --id "$sensor" --elf "$monitor" --receiver "$pi" --ssid "$ssid" --log monitor
python3 -Bu console.py --id "$s3" --monitor monitor --writes writes --log console
```

- The monitor capture produces `writes` and `stamps` beside the USB log. To stop the S3 observer after the final drain, create an empty `captured.json` beside `monitor`. Check the disconnect.
- The S3 reads the latest limit, then writes back **that same value** only after a confirmed read of this boot. The selected value stays unchanged. Each successful edit still advances the settings revision. Keep other editors off this trial. The edit can have a different cost from writing a new value.
- On the Pi run [web.py](web.py) against the **sensor's** address. Set `first` to the first sequence whose `APPEND` row reports `erases=1`. The file can appear after startup.

```sh
python3 -Bu web.py --source "$sensor_ip" --schedule first --log web
```

Both clients use the first observed erase to predict the next one 63 appends later. They request more often around the expected conversion, then again three samples later. Each has only one call outstanding. A prediction selects the workload. It cannot establish that the call reached the device during an erase.

## Compare intervals

The [analysis](study.py) checks the exact monitor image's saved identities, write times and erase spacing against the previously verified full-queue capture. It matches web replies to the sensor's acquisition time. It compares S3 request and response pairs with the C6 edit outcomes and service times.

- Use the Pi's monotonic clock for HTTP GET from initiation through body receipt. For BLE the Linux interval includes both USB transfers. The RTT comes from the S3's own timer around the GATT call. The service time comes from inside the C6 callback.
- [Clock alignment](align.py) needs no shared epoch. A USB timestamp or HTTP uptime must have occurred between request and reply on that client's clock. Retain the uncertainty of millisecond timestamps. For each end of the append use nearby observations within two seconds. Assume relative rate error up to 1,000 parts per million in either direction. Try a different bound with `--ppm`. This tolerance is a modeling choice.
- Require a positive overlap for every feasible alignment to count an overlapping call. Report indeterminate cases separately. An overlap places a request in flight during some of the append. Radio and OS scheduling, network traffic and the diagnostic probes also contribute to delays.
- The first rotation trains the schedule. Compare later complete pairs. Select calls starting within half a second of append start, including the uncertainty at both edges. Report counts, missing windows, the slowest call in each occupied window and the conditional overlap counts. Longer requests have more chances to overlap. Comparing only overlapping calls would bias the result.

Put only the four private observer logs in `$observations`. Keep the validated [Backlog](../Backlog/README.md) ZIP beside them. From the project root, run

```sh
lab=Examples/OfflineStorage/Rotation
python3 -B -m unittest discover -s "$lab"
python3 -B "$lab/study.py" rotation.zip --backlog backlog.zip --pack "$observations" > rotation.json
python3 -B "$lab/study.py" rotation.zip --backlog backlog.zip --check rotation.json
```

## What changes when each pair counts once?

The [captured client calls](results/clients.zip) give two different answers for BLE SET. Pooling calls, the median was 56.066 ms around a rotation and 41.124 ms around its control. **Six of ten pairs** had a higher median near the rotation. Four went the other way. A 14.942 ms difference between the pooled medians would be a poor prediction for the next individual window.

The [C6 trial](../Backlog/README.md) recorded 722 successful appends, including eleven rotations. The median append took 57,980 µs with a rotation and 684 µs without one. We used the first rotation at sequence 46 for scheduling only. The ten remaining rotations, from 109 through 676, each had a saved control three conversions later. All twenty windows contained calls of all three kinds. The first number in each pair below describes the rotation window.

| Request | Calls | Pooled median RTT in µs | Higher / equal / lower window medians | Median paired difference in µs |
| --- | ---: | ---: | ---: | ---: |
| HTTP GET | 96 / 92 | 101,235 / 101,287.5 | 4 / 0 / 6 | −163.75 |
| BLE READ | 100 / 105 | 43,635 / 43,662 | 6 / 0 / 4 | +51 |
| BLE SET | 103 / 105 | 56,066 / 41,124 | 6 / 0 / 4 | +7,481.25 |

Compute each window's median first. Subtract its control median, then take the median of those ten signed differences. Each pair counts once. Pooling gives more weight to windows that fit more requests. With one outstanding call at a time, a slow reply can itself reduce that count. Pairing also keeps each rotation beside its own later control. For SET the middle two differences were +47 and +14,915.5 µs. Their midpoint, +7,481.25 µs, describes a gap between observations. The fractions come from taking medians.

For responsiveness, compare the slowest call in each window too. A peak still depends on how many requests fit.

| Request | Higher / equal / lower peaks | Median paired peak difference in µs | Rotation peaks overlapping the append |
| --- | ---: | ---: | ---: |
| HTTP GET | 4 / 0 / 6 | −2,911 | 5 of 10 |
| BLE READ | 6 / 0 / 4 | +14,738 | 5 of 10 |
| BLE SET | 10 / 0 / 0 | +14,982.5 | 6 of 10 |

Four SET peak differences were only 43–81 µs. At sequences 550 and 553 the rotation median was **29,989.5 µs lower**, while the peak was **57 µs higher**. See the [individual pairs](paired.txt) before deciding which delay matters to the caller. The C6 edit callback itself had pooled medians of 794 and 793 µs. Its timer excludes the wait to reach that callback.

### How much does the clock assumption matter?

The [paired analysis](paired.py) reselects calls at 100, 1,000 and 10,000 ppm of allowed relative drift between the C6 and each observer. These bounds test sensitivity to an assumption. They do not measure oscillator drift. At each allowance it compares the identity and overlap label of each selected call against the 1,000 ppm run. All 601 calls retained their window and label. The widest HTTP boundary grew from 12,975 to 32,556 µs between the tightest and widest allowances. For USB it grew from 732 to 3,218 µs. Five GETs and one READ remained uncertain.

A stable label only describes the measured intervals under those assumptions. The USB interval includes host overhead, and the append includes more work than the erase. Four rotation-side SET peaks were outside the append altogether. This was one continuous drain with controls always later, repeated requests and other clients sharing the device. These comparisons cannot isolate an erase penalty.

### Replay the recorded pairs

From the repository root, verify the [device images](../Backlog/results/images.txt) against the Backlog capture, replay the original [aggregate results](results/expected.json), then check the paired table. Omit the final `--check` to print all pairs.

```sh
lab=Examples/OfflineStorage/Rotation
backlog=Examples/OfflineStorage/Backlog
python3 -B "$backlog/trial.py" "$backlog/results/trial.zip" --images "$backlog/results/images.txt" --check "$backlog/results/expected.json"
python3 -B "$lab/study.py" "$lab/results/clients.zip" --backlog "$backlog/results/trial.zip" --check "$lab/results/expected.json"
python3 -B "$lab/paired.py" --check
python3 -B -m unittest discover -s "$lab"
```

The paired report reads the monitor log and four client files directly from the two ZIPs. Its source digest covers those five inputs. The [tests](test_paired.py) independently recover the SET calls from the raw console using just the nearest USB timestamp at each append. Both extremes of that single-observation start-time bracket select the same calls as the full alignment in this recording. For each complete pair of appends, the paired check stops if either window has no calls. The aggregate analysis can still report unoccupied windows.
