# Who wakes a blocked upload?

Two faults can occur on the same network. An incorrect clock can make a certificate invalid, and a receiver can return a temporary 500. A retry that depends on another network event can leave a perfectly healthy recorder idle for hours. The [worker](../../RoomMonitor/main/durable.cpp) now has a timer as well. It checks the connection every 500 ms for 120 waits, keeps the original head and repeats every receipt check. The [host worker tests](../../RoomMonitor/DurableTest/README.md) separately cover wrong receipts, setup failure and repeated conflicts.

## C6 with SCD40 and the Pi

On the [durable image](results/images.txt), the C6 saved four readings with a bad clock and reopened all four on the next boot. The Pi then refused the first request. The [dashboard API](results/observations.json) showed `certificate` on the first boot and `refused` on the second. The C6 saved 13 more readings between refusal and retry. After 59.997498 seconds of waiting, the next attempt for the original head succeeded. The queue peaked at 18 and the API reported it empty by the second boot’s reading 18. The deliberate disconnect came later.

All 30 readings match the Pi database, with 30 commits and 30 releases. The longest interval within either boot was 4.91 seconds. The [replay](results/expected.json) checks the two device logs, commit log and database export. The selected API observations and the receiver’s numeric status are supplemental. This run exercises one transient refusal. A permanent refusal will continue to hold the head.

```sh
cd Examples/OfflineStorage/Repair
python3 -B check.py results --check results/expected.json
```

## Exercise the two causes

Start with an empty ring, the [durable monitor](../Delivery/README.md#run-the-durable-build), a valid bench identity and a fresh database. Run the [test receiver](../../RoomMonitor/Archive/README.md#bring-up-the-private-pi-receiver) with `--refuse-first`. The diagnostic changes the clock provided to one C6 boot. It never changes the time on the host or receiver.

On the Linux USB host put [bench.py](../../Bench/bench.py), [run.py](../Endurance/run.py) and [repair.py](repair.py) in one private directory if the checkout is unavailable. Use the bench Python environment. Set `sensor` to the C6 USB digest, `monitor` to the durable ELF SHA-256 and `pi` to the private address. Pipe the isolated Wi-Fi passphrase line to stdin.

```sh
umask 077
python3 -Bu repair.py --id "$sensor" --elf "$monitor" --receiver "$pi" --ssid "$ssid" --log monitor
```

1. First boot receives a time 32 days in the future, beyond this disposable identity's validity. Expect a certificate rejection and four saves without release. Check that the receiver made no commits.
2. Second boot gets the actual current time. The receiver returns 500 once before commit. Confirm its log has one `ARCHIVE injected_http=500` before the first stored row. The monitor waits about one minute. Keep the route, link and original receiver unchanged. Confirm the visible reason is `refused` and the queue still grows.
3. Expect one timed probe for the first boot's reading 1 and a matching receipt. Only after 20 releases from the second boot does the runner request a Wi-Fi disconnect. It waits for another lease and a fully drained release at sequence 26 or later. The C6 keeps sampling after capture.

Check the private receiver log before export. The [sanitized replay](check.py) sees the monitor's `refused` category and the resulting commits. The numeric 500 is a property of this specific receiver fixture. Keep the two observations separate.

```sh
lab=Examples/OfflineStorage
python3 -B "$lab/Repair/test_repair.py"
python3 -B "$lab/Delivery/export.py" "$raw/monitor" "$raw/server" "$raw/readings.db" "$out"
python3 -B "$lab/Repair/check.py" "$out"
```

Use a [consistent database backup](../Delivery/README.md#prepare-the-evidence) as input. These commands never contact a board. A real expired identity still needs a planned renewal or migration. Keep clocks accurate and preserve any remaining [pending readings](../Snapshot/README.md).
