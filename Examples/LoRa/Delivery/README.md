# What if both boards restart before a receipt arrives?

Start with [one request in RAM](../Pair/README.md) when the next observation supersedes the previous one. Keep a persistent queue when the caller needs a history. This example counts how often the GNSS receiver reported an available fix in eight status observations. After recovery, replay compares **every value and running total** against the source. Checking the final sum alone would miss a repeated zero.

This pair trusts the radio peer. To add a check before retiring a reading, try the [offline receipt exercise](../Receipt/README.md). It reuses this queue and ledger with two independent implementations of message authentication.

## Follow reading 4

The [Plus](../../Gnss/README.md) has the L76K. The [S3 kit and C6](../README.md#choose-the-two-boards) each have a Wio radio. The bench computer reads a completed USB status capture and [selects eight observations](source.py). It supplies the batch to the sender over USB. Only the two Wios exchange data and acknowledgements over the air. The host starts each phase and never supplies the readings again on resume.

A `1` means the receiver's last reported state was `fix` at that observation. A `0` covers expiry, waiting and any other unavailable state. Two observations can describe the same unexpired fix. The source logs transitions and roughly once a second between transitions. This is a historical count, unsuitable for calculating time coverage or displaying present position. No coordinates or satellite timestamps enter the USB logs or radio packets.

In the [S3 sender's first boot](results/s3-both/first-tx.txt), reading 4 carries the first recovered fix. The [C6](results/s3-both/first-rx.txt) saves the new total of two and restarts before replying. The sender waits for a reply and restarts on the first miss.

| After reopening storage | Sender | Receiver |
| --- | --- | --- |
| Before retry | [First ID 4, five pending](results/s3-both/resume-tx.txt) | [Last ID 4, total 2](results/s3-both/resume-rx.txt) |
| Retry of ID 4 | Same run, ID and value. Remove only after receiving its receipt. | Recognize the exact repeat. Answer again. Total stays at 2. |
| After another reset | [Next ID 9, zero pending](results/s3-both/inspect-tx.txt) | [Last ID 8, total 6](results/s3-both/inspect-rx.txt) |

A radio transmit completing, a receiver recording a change and a sender removing work are three separate events. **Save the effect and its identity together before acknowledging.** Apply a change to a copy, persist that copy, then publish it. This only covers the stored aggregate. A motor or another external effect needs independent feedback or reconciliation.

## Eight trials

All runs start with an eight-slot queue. The sender tries to add a ninth reading, checks that it was refused and verifies that the original queue is unchanged. A live source would need a policy for reporting or recovering a gap. Each trial ends with both boards reset and the final state read from flash.

| Case | Input | S3 sends | C6 sends | Expected recovery |
| --- | --- | --- | --- | --- |
| Clean | [Fresh parser pause](results/source.txt), `11100011` | [Logs](results/s3-clean/) | [Logs](results/c6-clean/) | Eight receipts. Sum 5. |
| Receiver restarts after saving | [Natural timeout](../../Gnss/results/long-live.txt), `11100111` | [Logs](results/s3-rx/) | [Logs](results/c6-rx/) | Three misses on 4. Five remain pending. Resume on 4. Sum 6. |
| Sender restarts after receipt, before removing 4 | [Recovery window](../../Gnss/README.md#when-a-longer-live-run-failed), `10011111` | [Logs](results/s3-tx/) | [Logs](results/c6-tx/) | Receipt 4 appears twice. The first recovered fix counts once. Sum 6. |
| Both restart | Same recovery window | [Logs](results/s3-both/) | [Logs](results/c6-both/) | One miss on 4. Both reopen from flash. Sum 6. |

### Measured cost and outcome

On 21 December 2026 UTC the [archive check](test_results.py) counted **64 new applications, six repeats, 66 matching receipts and eight missed attempts**. All eight final inspections agreed with the source. In both sender-only interruptions, the sender saw two valid receipts for reading 4 across two boots. Receipt count alone would overstate the number of new readings.

The 66 successful round trips took 125–146 ms with a median of 141 ms. Misses took 449–450 ms including transmission. The [simpler application](../Pair/README.md#two-radios-on-the-bench) had a 121 ms median. Payload size, timeouts, firmware and flash activity all changed. The 20 ms difference cannot be assigned to flash alone.

| Host | Application bytes | Increase over Pair | Linked DIRAM used | Increase over Pair | Minimum free main stack |
| --- | ---: | ---: | ---: | ---: | ---: |
| S3 kit | 211,216 | 21,024 | 55,947 B | 1,972 B | 2,404 B |
| C6 header | 195,680 | 23,376 | 54,452 B | 2,278 B | 2,852 B |

Compare [binary lengths](images.sha256) with `wc -c` and the DIRAM used field in `python3 -m esp_idf_size --format json2` on each `wio_delivery.map`. DIRAM includes linked code and data. Runtime heap and the separate NVS partition are excluded. Stack is the minimum reported remaining space in the 4,096-byte main task across completed phases. A cut ends before a stack sample.

After the C6 sent the last batch, a [sender inspection](refused/tx.txt) and [receiver inspection](refused/rx.txt) on fresh boots both rejected an incorrect run and the opposite role. Each returned the original saved state on the correct request. An initial checker compared the entire final line and rejected the S3 inspection. The original and repeated checks of that state showed 2,452 and 2,564 bytes of stack headroom. The [regression test](test_run.py) now checks this per-boot measurement independently while requiring the stored state to match exactly.

### Did zero readings arrive?

A separate ninth run put [eight unavailable observations](../../Gnss/results/gap2.txt) through a two-board restart. The C6 [reopened at ID 4](no-fix/resume-rx.txt) and [finished at ID 8 with sum 0](no-fix/inspect-rx.txt). The S3 [had nothing pending](no-fix/inspect-tx.txt). A receiver showing only the sum would look identical before and after delivery. Keep the count as well as the aggregate. This case is excluded from the timing table and eight-trial totals above.

## What carries over

- The [HaLow queue, ledger and packet codec](../../HaLow/Delivery/delivery.cpp), [two-slot NVS adapter](../../HaLow/Delivery/store.cpp) and [partition table](../../HaLow/Delivery/partitions.csv) compile unchanged for both chips. The receiver remembers just the most recent ID and value. This relies on one sender and one outstanding reading in order.
- The [radio and SPI code](../Pair/main/radio.cpp) stays with the Wios. The application's [protocol header](main/protocol.hpp) selects the 20-byte format and constrains IDs and values. [CMake](main/CMakeLists.txt) puts this header first for this build. The simple example keeps its 12-byte format.
- The [owner task](main/main.cpp) decides when to retry and save. An empty receive window is an ordinary result. An adapter error stops the trial. The sender waits up to 400 ms after TX for a matching receipt, with up to three attempts. The receiver delays a reply by 50 ms and listens for up to 1.5 s after the last new reading within an eight-second session. USB orchestration starts a fresh session for recovery.
- An explicit `SEED` or `CUT` replaces both boards' previous series when sent to each. `RESUME` and `INSPECT` must match an existing role and run. If a write fails, stop and reload on a fresh boot. See the [storage fault experiments](../../HaLow/Delivery/README.md#when-flash-disagrees-with-the-return-value) for uncertain writes. A version and CRC cannot detect every rollback or the disappearance of the latest record.

These are intentional software restarts between completed operations. The [runner](run.py) records the new boot's software reset reason separately from the request to restart. Before each phase it also issues a USB reset and requires one boot of the expected image on each board. The trial establishes recovery after those resets. Loss of power during a flash write, storage wear, simultaneous writers, authentication and resistance to forged replies are outside this experiment.

## Reproduce

From the workspace root, run the offline checks or build with the current SDK. The [build](build.sh) checks the same pinned Semtech driver as Pair. It uses ESP-IDF 6.1.1, GNU C++26 and GNU C23 at `-Os` with exceptions and RTTI disabled.

```sh
./Examples/LoRa/Delivery/check.sh
SANITIZE=1 ./Examples/LoRa/Delivery/check.sh
# Activate your ESP-IDF environment first.
./check.sh latest
cd Examples/LoRa/Delivery
./build.sh s3-b2b
./build.sh c6-header
shasum -a 256 -c images.sha256
```

**US bench only.** Follow the [hardware, antenna, separation and radio conditions](../Pair/README.md#hardware-and-limits) and the [USB inventory and flash checks](../../Bench/README.md#know-which-board-will-change). Export the private `USB_HOST`, `WIO_S3_ID` and `WIO_C6_ID` values. Flashing replaces the application and partition table. This lab uses a dedicated 24 KiB NVS partition at `0x210000` on both boards. Use dedicated devices. No network service or Meshtastic software is involved.

```sh
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_S3_ID" --profile sense flash .build/s3-b2b/esp32s3
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_C6_ID" --profile c6 flash .build/c6-header/esp32c6
```

Boot alone leaves both radios waiting. The following commands **transmit and replace saved test state**. Use new destinations. The archived inputs work without a third board. For a fresh input substitute a [complete Plus gap capture](../../Gnss/README.md) for `results/source.txt`. Radio output contains public experiment IDs and status bits. Review logs before sharing.

```sh
set -e
out=$(mktemp -d)
for tx in s3 c6; do
    python3 -B run.py clean "$out/$tx-clean" --sender "$tx" --us-antennas --capture results/source.txt
    python3 -B run.py rx "$out/$tx-rx" --sender "$tx" --us-antennas --source live
    python3 -B run.py tx "$out/$tx-tx" --sender "$tx" --us-antennas --source recovery
    python3 -B run.py both "$out/$tx-both" --sender "$tx" --us-antennas --source recovery
done
python3 -B refusal.py "$out/c6-both" "$out/refused" --probe c6
python3 -B run.py both "$out/no-fix" --sender s3 --us-antennas --capture ../../Gnss/results/gap2.txt
```

[Replay](replay.py) expects exactly the planned events. An extra packet loss or a different restart point fails the trial even if the application eventually catches up. Keep that trace for investigation. The [inspection probe](refusal.py) issues only `INSPECT` commands, each on a fresh boot.
