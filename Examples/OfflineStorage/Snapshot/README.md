# Read a stopped outbox

Use this host tool before retiring a receiver with undelivered samples. It accepts an exact 262,144-byte plaintext [FlashRing](../FlashRing/README.md) `outbox` snapshot. Keep the original dump and redirect the CSV to a **different** file. A shell truncates the redirect target before the reader starts.

## Stop the C6 and copy the partition

**Acquisition resets the C6 into download mode.** This loses unsaved work in RAM and can interrupt a pending write. Stop other users of the USB port and wait for any work you can finish first. Confirm the physical board and installed storage layout. The [Linux bench](../../Bench/README.md#prepare-the-linux-usb-host-once) uses pyserial and esptool 5.7.0. Run these commands from [OfflineStorage](../README.md) on the build host.

```sh
python3 -B ../Bench/bench.py --host "$USB_HOST" list
```

Match `C6_ID` to the 16-character digest of the sensor C6. The ID selects a device. Check the actual carrier and attachments separately. Use a new file in a private directory outside the checkout. The dump can contain already delivered readings.

```sh
umask 077
private=$(mktemp -d)
python3 -B Snapshot/acquire.py --host "$USB_HOST" --id "$C6_ID" --stop "$private/outbox.bin"
```

[Acquisition](acquire.py) takes the bench lock and opens the one persistent USB link. It checks the chip, protection settings, physical flash size and the entire [lab partition table](../Comparison/partitions.csv) in one [esptool session](https://docs.espressif.com/projects/esptool/en/latest/esp32c6/esptool/scripting.html). The recorded [table digest](../Comparison/results/images.json) covers the writable plaintext data partition of subtype `0x40` at `0x320000` with size `0x40000`. The durable monitor, Preload and Comparison share that layout. The ordinary monitor omits the partition and fails this check. A matching table alone cannot distinguish FlashRing from LittleFS.

Only the outbox and its transfer checksum return to the build host. The helper checks both length and digest, then creates the requested local file by hard link without replacing an existing path. It performs no flash writes and never asks the loader to restart the app. **After success the app remains stopped.** On failure, check the board state before continuing. When ready to run the original firmware, reset the board explicitly. That app can modify the queue during startup.

## Decode the copy

With a C++26 host compiler and the snapshot above, run

```sh
./Snapshot/read.sh "$private/outbox.bin" > "$private/pending.csv"
```

The reader loads the file read-only and closes it. [FlashRing](../FlashRing/flash_ring.cpp) recovers the copy, walks the FIFO using its normal acknowledgements in RAM, then reopens the empty copy. A length, recovery or traversal error exits nonzero without printing CSV. Check the exit status before using the output, since a failed output device can leave a partial file.

On success, the first line is `destination,boot,sequence,time_ms,ppm,temp_mc,rh_milli`. A header alone means no pending records. Preserve both 16-digit lowercase hexadecimal tags as text, including leading zeros. A partly written commit can still represent a valid sample. A lost receipt can leave an already delivered sample pending.

A successful export checks the pending records. The ring still checks the structure and order of released records, but skips their payload checksums. A CSV export cannot certify the whole flash chip or establish that a retired record is present at the receiver.

Before importing, match each destination to its intended receiver. Compare boot and sequence against the receiver’s records and check all values for any existing identity. Investigate disagreements. Exporting neither records delivery nor removes anything from the device.

If the reader reports corruption, keep the binary and the device unchanged for investigation. To check repeatability while the app is stopped, capture again to a different name and compare with `cmp`. Matching dumps establish repeatability of those reads only. Never infer that an unreadable queue is empty.

## Preserve undelivered readings after a receiver change

If the old receiver is gone, keep the dump and use the **original public CA PEM** from the monitor build. After a successful decode, run this from [OfflineStorage](../README.md) with a fresh filename on a filesystem supporting hard links.

```sh
python3 -B Snapshot/archive.py "$private/pending.csv" --ca "$old_ca" --out "$private/recovered.sqlite"
```

[The archive tool](archive.py) derives the original destination tag from the normalized PEM bytes. It accepts 1–3,969 canonical rows. Within a boot, sequence must increase and acquisition uptime must never go backwards. Gaps are possible. It closes and reopens a temporary SQLite file, reconstructs the CSV in queue order and compares every byte before publishing the new file. It refuses to overwrite an existing path.

Check the reported count against the expected backlog. Read `pending` in `position` order. The `source` table records the CSV and normalized CA SHA-256 digests. The archive contains plaintext and records no receiver acknowledgements or receipt times. A match proves the supplied CSV survived the import. A truncated export ending at a whole row could still pass. Preserve the original binary, keep an independent copy and reconcile any earlier receipts before deciding whether to clear the device.

## Check one boot before clearing

The 4 MB XIAO ESP32-C6 with the SCD40 filled its [flash ring](../FlashRing/README.md) after an interruption. All **3,969 CSV rows matched 3,969 archived rows** from one boot, sequences 1 through 3,969. The first and last acquisitions were **5 h 13 min 33.990 s apart**. Across 3,968 intervals, the minimum and median were 4,630 ms, the mean was 4,741.43 ms and the maximum was 4,950 ms. The dump, readings and archive stay private.

Run [the coverage check](coverage.py) on the closed archive and an unchanged CSV. Supply the expected count independently, using 3969 only for a full queue. The check reopens SQLite read-only, verifies the schema and input digest, checks each queue position and compares the entire reconstructed CSV byte for byte. Pass the original public CA when available. Omitting `--ca` checks the destination against the digest stored in the archive alone.

```sh
python3 -B Snapshot/coverage.py "$private/pending.csv" "$private/recovered.sqlite" --expect 3969 --ca "$old_ca"
```

This span requires at least two consecutive readings with strictly increasing times on one boot. Multi-boot or gapped queues can still be archived. Sensor uptime cannot tell us when the receiver went away, how long the queue stayed full, how many later readings were lost or what the receiver stored. Reconcile the records separately before clearing anything.

## What a receiver change looked like

A twelve-hour attempt lost all three USB captures. A Pi reboot also removed the temporary recorder identity. The cause of the interruptions is unknown. The last surviving recorder backup matched 1,308 readings. The C6 log shows 25 more saves, receipts and releases through reading 1,333. The backup cannot confirm those 25 and a missing row in that older backup cannot establish a loss. The S3 completed 207 reads before the interruption. Keep these partial results separate from a completed [endurance run](../Endurance/README.md).

A **later boot** filled the queue while the monitor lacked its usual provisioning. We took two identical stopped snapshots, decoded them and saved the pending archive under the old identity. Then we started the [new image](../Repair/results/images.txt) with the same partition layout and a different recorder CA. The [device and API observations](migration.txt) show why both the queue depth and the current reason matter.

- Startup recovered all 3,969 pending readings. The serial error `4` appeared as `destination` in the API. At sequence 17 the C6 had sent zero, with 17 new readings unavailable for archival. The full-queue rejection counter remained zero because the worker had already stopped accepting work.
- A third stopped snapshot after that boot matched both earlier copies byte for byte. No old sample was relabeled for delivery. We verified the private SQLite copy against the CSV and old public CA, then retired the lab queue explicitly. A copy in that archive is still pending from the receiver’s perspective.

The published extract collapses repeated API observations. The private dumps and sensor values stay off the public evidence path. For future runs keep the disposable recorder identity, database and commit log on persistent storage with restricted access. Plan recovery before deleting any of them.

## Clear only a retired lab outbox

**This separate operation replaces the application and destroys every pending reading.** Use it only after preserving the dump and reconciling the records or explicitly accepting their loss. Keep the board connected to the same port. The [Comparison firmware](../Comparison/main/main.cpp) checks the outbox location and size again before erasing it. Its bench flash layout leaves both NVS partitions alone.

From the workspace root, activate the SDK, build the flash comparison and check its expected ELF digest.

```sh
# Activate your ESP-IDF environment first.
cd Examples/OfflineStorage
./Comparison/build.sh flash
(cd Comparison && python3 -B -c 'from images import inspect; print(inspect("flash")["elf"])')
python3 -B ../Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" flash Comparison/.build/flash
```

Confirm the `FLASH verified elf=` digest matches. Reset into this image and wait for `READY store=flash`.

```sh
python3 -B ../Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --reset --until '^READY store=flash$' --seconds 20
```

Only after those checks, request one erase. Stop on any failure.

```sh
python3 -B ../Bench/bench.py --host "$USB_HOST" --profile c6 --id "$C6_ID" \
    console --send 'CLEAR OUTBOX' --until '^END ' --seconds 30
```

Check the same ELF digest in `BENCH store=flash` and require `END PASS`. To confirm a blank partition, capture a fresh binary before installing the next app and verify that every byte is `0xff`. Reflash the intended firmware when ready. Keep both the dump and the receiver records until the decision about outstanding data is final.

## Check on the host

```sh
./Snapshot/check.sh
SANITIZE=1 ./Snapshot/check.sh
```

The [archive tests](Tests/test_archive.py) use OpenSSL 3 for a disposable CA. They cover a full synthetic queue, mixed boots, bad input, a changed database, interruption and competing output creation. The [acquisition tests](Tests/test_acquire.py) simulate SSH, serial enumeration and the loader. They check the two read ranges, reject protected or mismatched boards and prevent publishing a damaged transfer or overwriting an existing file. The [reader checks](Tests/check.py) compare every CSV row from a [Preload](../Preload/README.md) run of 3,969 samples on simulated flash. They cover physical wrap, retired heads, interrupted commits, acknowledgements and sector handoff, malformed input and unchanged input bytes. These simulations exercise the queue’s recovery rules. They cannot establish that a snapshot was taken consistently or that the intended receiver stored a sample.
