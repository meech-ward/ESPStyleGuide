# Keep recording while an HTTPS upload waits

A XIAO ESP32-C6 reads a real SCD40. A second C6 drives a round display over HTTP. An 8 MB XIAO ESP32-S3 Sense subscribes to BLE. On an isolated Raspberry Pi, a WebSocket recorder saves each reading to SQLite and the HTTPS service separately accepts a copy of its CO₂ value. The C6 also accepts short-lived commands for its onboard LED.

[See where each of the 27 readings went](results/delivery.html) · [Worker](main/upload.cpp) · [Host tests](check.cpp) · [Offline replay](replay.py)

| Exercise | Requested | SQLite | Stored by HTTPS service | ACKs confirmed by C6 | BLE / display IDs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Delayed and oversized replies | 5 | 5 | 5 | 4 | 5 / 5 |
| Clear the destination | 5 | 5 | 4 | 3 | 5 / 5 |
| Pause uploads | 5 | 5 | 4 | 4 | 5 / 5 |
| Pause the recorder | 12 | 10 | 12 | 12 | 12 / 12 |

**Count each path independently.** An upload missing from the service says nothing about the recorder. A missing ACK says little about storage. Each row has its own boot and starts at ID 1. The earlier certificate mismatch is a separate recovery exercise.

Read [the standalone HTTPS client](../../../HttpsSample/README.md) and [the ordinary combined publisher](../Coexist/README.md) first. This experiment adds an independent consumer to that publisher. It has no cloud account. The USB clock, local trust root, unauthenticated control channel and in-memory HTTPS service are lab fixtures.

## Follow one reading

1. The [sampler](../main/sample.cpp) hands over a value. The [integration diff](compose.patch) takes the sequence assigned under the history lock. The sampler publishes its BLE snapshot and offers a copy to the upload worker after releasing the lock. The original [history](../main/history.hpp) keeps its own six slots and ACK rules.
2. [The uploader](main/upload.cpp) puts a 12-byte value into a two-item FreeRTOS queue with a zero wait. The worker may already own one item. If both slots are full, the newest offer increments `full`. If no stable destination is selected, it increments `skipped`. Neither outcome deletes a history row.
3. On the worker task, [one HTTPS attempt](../../../HttpsSample/main/transfer.cpp) returns `std::expected<void, Failure>`. The Pi deduplicates identical writes to the same path for one fixture run. A single retry is allowed after a 503 or timeout. An oversized reply is terminal. Only a matching ACK increments `sent`.
4. Changing the destination invalidates pending work, including retries. An HTTP request already in flight can still reach the original destination. A stale result increments `stale`. Setting the original address again creates a new selection. The worker leaves prior jobs behind. On a Wi-Fi outage an address can still be selected, and a fresh request may fail to connect.
5. Ask for `UPLOAD` on the existing control socket. Read counters individually during work. After both sampler and worker are idle, check `offered = accepted + full + skipped` and `accepted = sent + failed + stale`. The `retries` count covers additional attempts that actually began. A log line with `retry=1` only schedules a retry.

The service keys requests by sequence for **one boot and one batch**. The [recorder](../exercise.py) separately keys its rows by boot and sequence. A production uploader needs durable operation identities, persistence, access control and reconciliation. Do not infer exactly-once delivery from these checks.

## Run it on the three boards

Use the [bench helper](../../../Bench/README.md) with the physical USB selectors for each board. Leave the round display’s SD slot and RTC battery holder empty. The Sense uses only its radio. Use Python 3.9 or later and OpenSSL 3 on the Pi. Keep the Pi service and the local observer on the same Pi. Use one fresh directory, server, database and sender boot per run.

| Question | Pi script | Observer flag | Firmware |
| --- | --- | --- | --- |
| Can the local command expire during a delayed acknowledgement? | [serve_mixed.py](serve_mixed.py) | None | Ordinary |
| Does an old retry survive clearing and restoring the destination? | [cancel_peer.py](cancel_peer.py) | `--cancel` | Ordinary |
| What happens when the recorder falls behind? | [history_peer.py](history_peer.py) | Run [slow.py](slow.py) instead of trial.py, no flag | Ordinary |
| What happens to history when upload capacity is exhausted? | [stall_peer.py](stall_peer.py) | `--stall` | Apply [the one-delay patch](stall.patch) in a disposable source copy |

1. Copy the chosen script, [serve_mixed.py](serve_mixed.py), [serve.py](../../../HttpsSample/serve.py), [trial.py](trial.py) and [exercise.py](../exercise.py) into that directory. Include [slow.py](slow.py) for the twelve-reading experiment. Run the following there with the selected script and the Pi's test-interface address. Keep this process running in its own terminal.

   ```sh
   python3 -Bu "$SCRIPT" --bind "$PI_IP" --ca-out ca.pem > peer
   ```

2. Wait for `READY port=8443` in `peer`. Copy the public `ca.pem` back to the build host. The service waits for up to 30 minutes. For the stall experiment only, run `patch -p1 < Examples/Control/Wifi/Upload/stall.patch` from the root of the disposable copy before building. For every experiment run `./check.sh upload "$CA_FILE"` and wait for completion. The [build](build.sh) applies the control changes to a temporary copy, so the ordinary publisher remains independently buildable.
3. Flash `Examples/Control/Wifi/Upload/.build/esp32c6` to the sensor C6 with `--ca "$CA_FILE"`. Set `CLOCK <current Unix seconds>` over USB and wait for `TIME OK`, then provision the isolated Wi-Fi link. Recheck the same CA with the join command. Keep the sender's address and the final eight hex digits of the boot ID. A single `python3 -B exercise.py "$C6_IP" --probe` from the Pi reports the boot without starting a batch. Leave SOURCE unset.
4. Build the [panel](../../../AirDisplay/README.md) with `./check.sh display panel` and the [subscriber](../../../AirBle/README.md) with `./check.sh air-ble sense`. Flash their respective build outputs. Provision the panel. Send it `SOURCE <sensor IPv4>`. Send the Sense `WATCH <eight hex digits>`. Capture both consoles until each reports WAITING, then keep recording until the final reading has become STALE. Release the sender's USB console for the relay.
5. Run the relay on the development machine with the same private Pi directory. Set `OBSERVER` to `trial.py` for the five-reading experiments and `slow.py` for the twelve-reading experiment. Set `MODE` to the optional flag from the table, empty if none is given. The Pi process and USB relay exchange confirmations on standard input and output. The relay sets and clears the source. In the cancellation experiment it also clears SOURCE **after** the server has recorded reading 2, and restores it after reading 3.

   ```sh
   python3 -Bu Examples/ConnectedLight/Bench/relay.py \
       --host "$USB_HOST" --c6 "$SENSOR_ID" --c6-only --source "$PI_IP" -- \
       ssh -T "$PI_HOST" "cd '$PI_DIR' && python3 -Bu $OBSERVER $C6_IP --db history.sqlite --peer peer $MODE" \
       > capture
   ```

6. Require the Pi's PASS, the observer's PASS and RELAY CLOSED. Keep the SQLite rows and batch outcome, firmware identities and all three device logs. Stop the subscriber with `STOP` and clear the panel with `SOURCE 0.0.0.0`. After an interruption check the sensor's destination too. Preserve the original database and [resume the recorder](../Recovery.md) on the same boot if readings remain. Start a fresh fixture before repeating a trial.

## Evidence

Run `SANITIZE=1 ./Examples/Control/Wifi/Upload/check.sh` offline. It checks the actual [worker](main/upload.cpp) against a [controlled scheduler and transfer](check.cpp), tests the Pi policies and replays the device evidence. [The observer](trial.py) verifies the database transaction before each ACK. [The replay](replay.py) checks the saved rows, transcript, independent service log and both consumers. The panel records IDs, age and display state. Numeric readings come from the BLE subscriber, WebSocket record and HTTP response. The recordings do not establish what a person saw on the panel.

[Regenerate the page](report.py) from this directory with `python3 -B report.py`. The check script verifies the page against the recordings without rewriting it. The [mutation tests](test_replay.py) reject 1,274 individual changes across the four trials before the separate [file digest check](results/SHA256SUMS).

### Reply lost after storage

The [Pi](results/Retry/peer.txt) received seven requests for five readings. The [board and observer](results/Retry/capture.txt) saw a 503 before storage for reading 2. The next attempt succeeded. The Pi stored reading 3, waited six seconds to send the response and recognized a repeat with the same value. The first request occupied the worker for 3.703 s. Between observing the write and seeing its retry, the Pi applied a 40% command, checked its expiry and queried both resource and worker state in 405 ms. The C6 measured **251 ms to local expiry**. The onboard LED indicates nonzero commands without dimming.

Reading **4** reached the service, but the reply was 128 bytes. The C6 rejected that response, counted an unconfirmed upload and confirmed reading 5. [SQLite](results/Retry/history.txt) contained all five readings. The [BLE subscriber](results/Retry/sense.txt) received all five notifications at reported ages of 20–51 ms. The [panel](results/Retry/panel.txt) recorded one HTTP timeout before the first reading and later showed every ID. Acquisition intervals were 4.690–4.880 s. These clocks do not measure the same interval.

### Wrong input during a rebuild

[The earlier attempt](Mismatch/README.md) ended when the C6 refused TLS. After the relay cleared the destination, the recorder could still reconcile a committed row with an uncertain ACK and recover all five readings. This run motivated the [preflight check](../../../Bench/README.md#check-the-exact-https-image).

### Cancel a write in progress

After the [Pi](results/Cancel/peer.txt) stored 2 it delayed the response. The [observer](results/Cancel/capture.txt) cleared the destination over USB. The worker timed out after 3.623 s and classified the job as stale. Upload 3 was skipped while the address was unset. On restoring the **same address**, 4 and 5 arrived. There was no retry for 2 or late transmission of 3. The server held four values, the client confirmed three, and [SQLite](results/Cancel/history.txt), [BLE](results/Cancel/sense.txt) and the [display](results/Cancel/panel.txt) had five IDs each.

### Stop the worker for 17.5 seconds

The diagnostic build delays the worker once, just after taking item 1. This time is outside the HTTP request measurement. [The observer](results/Stall/capture.txt) saw the two waiting slots fill with 2 and 3. When 4 arrived, the queue refused it. The [Pi](results/Stall/peer.txt) received 1, 2, 3 and 5. Reading 4 and reading 5 were both 1,062 ppm. Their different IDs, temperatures and timestamps matter. [SQLite](results/Stall/history.txt), [BLE](results/Stall/sense.txt) and the [display](results/Stall/panel.txt) all retained the distinction.

The C6 reported just **two** confirmations when the Pi queried it after recording reading 5. The relay observed the third confirmation on its USB stream eight milliseconds after receiving that status from the Pi. The final count was four. A single snapshot taken during delivery would have understated the result.

### Stop acknowledging the recorder

The [twelve-reading observer](slow.py) committed reading 1 but deliberately withheld its WebSocket ACK. The C6 retained 1–6, counted 7 and 8 as dropped and continued to assign IDs. The [Pi reconnected](results/Slow/capture.txt) on the same boot. It reconciled the existing row, drained the six pending rows and kept up with 9–12. [SQLite](results/Slow/history.txt) ended with ten unique rows. The [HTTPS service](results/Slow/peer.txt) confirmed all twelve, the [subscriber](results/Slow/sense.txt) saw all twelve, and the [panel](results/Slow/panel.txt) observed every ID in 72 polls. This is the reverse of the blocked uploader. The missing rows are specific to a single consumer.

The observer cross-checks 7 and 8 against HTTP and BLE. Those readings have no acquisition timestamp in SQLite. The longer interval between stored rows 6 and 9 spans two dropped IDs. It is not a measured sampler stall. This run also crossed the single-digit sequence boundary and verified the longer ACK bodies.

### MCU cost

These XIAO ESP32-C6 runs used 4 MB flash, ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, and [jef-sure/scd4x 0.3.0](../dependencies.lock.esp32c6). The mapped build with the cancellation fixture measured 1,428,576 app bytes, **107,920 more** than the 1,320,656-byte coexist image. The 1,536,000-byte application partition retained 107,424 bytes. The retry capture used the build before remapping source paths. Its binary and the later stall diagnostic each measured 1,428,608 bytes.

[The ESP-IDF map comparison](results/size.csv) for a matching feature set measured 1,476 additional DIRAM bytes, including 1,368 in `.bss`, eight in `.data` and 100 in `.text`. The worker also requests an 8,192-byte stack, queue storage and task overhead at startup. The 24 bytes for waiting payloads alone describe very little of the cost. During the retry run minimum free internal heap reached 189,708 bytes. The worker's smallest reported unused stack was 4,276 bytes. The corresponding cancellation figures were 189,700 and 4,196 bytes. With the recorder held for eight offers and then resumed, the minimum free internal heap was 183,984 bytes and the upload task retained 4,196 bytes of stack margin. Each is an observed margin for one workload.

Each fresh fixture changes the embedded public test root. To compare build locations, use **the same public CA file** for both builds and compare `wifi_control.elf`, `wifi_control.bin`, the bootloader binary and the partition table. Two source directories produced identical files with a common root, including the final twelve-reading capture. With the final source map the cancellation image also matched its independent rebuild. Each recording begins with the corresponding ELF digest. Keep private keys out of the workspace. The public test roots expire and are omitted from these archives, so a new run will have a different digest.
