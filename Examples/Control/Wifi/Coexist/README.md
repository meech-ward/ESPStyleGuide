# One SCD40, three destinations

The 94-reading and restart recordings below preserve their original images. For the subsequent firmware and its failure cases see [retries after a sensor or notification failure](../Recovery/README.md), [a failed I²C stop](../Recovery/Nack.md) and [BLE cancellation](../../../AirBle/README.md).

[Compare deliveries](delivery.html) · [Inspect the Pi history](history.html) · [Firmware](../main/main.cpp) · [Connection contracts](../../../Connections.md)

A 4 MB XIAO ESP32-C6 samples the SCD40 once per conversion. It assigns one sequence number before deciding whether a reading fits in the history queue. A second C6 drives the round display over SPI and fetches the latest reading over HTTP. An 8 MB S3 Sense watches BLE. A Pi stores WebSocket deliveries in SQLite. The camera and microphone stayed idle. The display had no SD card or RTC battery.

## What reached each destination

The panel observed **94 of 94** sequence numbers over 385 polls. BLE received **93 of 94**, with 92 notifications and one read of a nonempty value. SQLite retained **90 of 94**. The deliberate pauses affected different IDs, so 89 reached all three. Every destination observed the last 60. The sender measured 466.210 seconds from reading 1 to 94. Intervals within the last batch were 4.629–4.930 seconds.

All five trials used the same sender boot and database. Each trial deliberately broke the connection after committing its first row and before the acknowledgement. Each retry had to match the original payload including the timestamp. Every successful commit was checked by reading SQLite.

| Sequences | Deliberate change | Observation |
| --- | --- | --- |
| [1–12](normal.txt) | All paths connected. Wait after 12. | Both live consumers expired 12 after 12 seconds. The receiver recognized the duplicate of 1. |
| [13–18](wifi-loss.txt) | [Disconnect Wi-Fi](wifi-drop.txt) with the socket open after saving 13. | The previous socket timed out. The first reconnect worked. The Pi compared and acknowledged 13. The panel retained 13 OFFLINE at poll 65 and recovered with 13 aged four seconds. BLE continued without resubscribing. |
| [19–28](overflow.txt) | Pause the recorder through ten offers. | The oldest six readings remained in the FIFO. Both live consumers saw 25–28 while the recorder reported four drops. |
| [29–34](ble-loss.txt) | [Stop the Sense](stop1.txt) after 30. Confirm [the sender saw it leave](sender-stop1.txt). Watch again after the Pi acknowledged 32. | No notification was submitted for 31 or 32. The first GATT read returned 32 with an age of 1,490 ms. Notifications resumed at 33. |
| [35–94](steady.txt) | Run for 60 conversions. | A separate HTTP timeout occurred during normal traffic. At poll 248 the display held 59 OFFLINE and at 249 it received 60. The logs do not identify the cause. |

The [display log](panel.txt) records the sequence, freshness and completed draw. It cannot prove which pixels were visible or what values were painted. The [interactive display test](../../../AirDisplay/README.md#guided-touch-and-color-check) checked physical touch and color separately. The [two](ble1.txt) [Sense captures](ble2.txt) include CO₂, temperature and humidity. The replay compares those values with HTTP snapshots or history rows. It checks the [final local stop](stop2.txt) separately from the [publisher counters](sender-stop2.txt). Age in a notification includes the sender's time since measurement. It cannot establish end-to-end latency between unsynchronized clocks.

## C++ interface and cost

The [sampler](../main/sample.cpp) owns I²C. It copies the latest sample under the recorder mutex and releases the lock before [publishing](../main/ble_latest.hpp). A later error keeps the last good data and its original time. A single pending value can be overwritten. The [NimBLE owner](../main/ble_latest.cpp) checks the slot after each host event or a 50 ms blocking wait. This creates periodic wakeups while idle. The profile runs to reset and has no in-process Bluetooth shutdown. A GATT read peeks at pending data so the subsequent notification still runs. The [host test](../BleLatestTest/README.md) covers overwrites, error delivery, read ordering and submission failures.

The combined image requires the larger single-application partition. On ESP-IDF 6.1.1 with Espressif GCC 15.2.0, GNU C++26, GNU C23, `-Os`, exceptions and RTTI off, the application used 1,320,256 bytes, leaving 215,744 bytes in the partition. The Wi-Fi-only `sensor` rebuild used 952,464 bytes. The originally tested Wi-Fi-only image was 952,480 bytes. This comparison includes the stack and supporting code for Bluetooth. It is a flash comparison. The FIFO uses 272 bytes for the same six-slot history in both profiles.

The minimum reported sender heap was 227,680 bytes. The HTTP, sampler, expiry and NimBLE tasks reported at least 4,156, 4,928, 2,700 and 3,616 bytes of unused stack respectively. The minimum Sense worker margin was 3,552 bytes. Notification ages at the Sense were 8–49 ms, median 29 ms. These measurements apply to a single watcher at this sensor rate. They do not establish battery life or maximum throughput.

## Repeat on an isolated test network

1. Follow the [wiring and Wi-Fi setup](../../../AirStation/History/scd40/README.md#run-on-an-isolated-bench). Use `./check.sh wifi coexist`, `./check.sh display panel` and `./check.sh air-ble sense`. Flash the full profiles including their partition tables using the [bench tool](../../../Bench/README.md). Choose the 4 MB C6 sensor, the separate 4 MB display C6 and the 8 MB Sense. The publisher is in `Examples/Control/Wifi/.build/esp32c6-coexist`. Supply Wi-Fi privately to the C6s over USB. These lab interfaces are unauthenticated.
2. Put [exercise.py](../exercise.py), [sensor_trial.py](../sensor_trial.py) and [flow.py](../flow.py) together on the Pi. Start with a new database. Take the 16-digit boot token from `python3 exercise.py "$IP" --probe` and set `BOOT` on the Pi. A probe takes control, so keep additional probes and other controllers closed during each trial.
3. On the display send `SOURCE` followed by a space and the sensor's IPv4 address. On the Sense send `WATCH` followed by a space and the last eight lowercase hex digits of the token. Wait for a successful subscription and an empty read. Capture the consoles. Use the table above for when to wait, issue `DROP` on the sender, or send `STOP` and another `WATCH` on the Sense.
4. Run these commands in order on the Pi. A normal sensor interval was about five seconds. Leave the display running throughout. After the last expiry, send `STOP` to the Sense and check both peers.

```sh
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 12
python3 -Bu flow.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 6
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 10 --outage
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 6
python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 60
```

## Replay without the hardware

Run `python3 -B Examples/Control/Wifi/Coexist/replay_run.py` and `python3 -B Examples/Control/Wifi/Coexist/test_replay.py` from the root. The replay checks these specific recorded trials, rebuilds one temporary database, and compares the history export and delivery page. For fresh runs, use the client scripts' own replay modes and set the expected boot, timings, interruptions and firmware identities from your captures.

The flash verification line in each file comes from the corresponding bench flash. The panel's source boot annotation is from the Pi. The Wi-Fi drop excerpt contains only the disconnect, command result and redacted lease. The BLE and panel logs cover their named observation intervals. No credentials, board selectors or device addresses are needed for replay.

## A watch that survives a sensor reboot

A boot nonce makes a poor long-lived BLE name. For a second run we set [a fixed public selector](../watch.defaults) on the sensor, keeping a fresh boot nonce in every packet. One `WATCH a17c0001` and one display `SOURCE` lasted for the entire trial. Use a different selector for another nearby station. It does not verify identity.

- The Pi saved [two readings on boot A](Restart/first.txt). A [bench probe](Restart/reset.txt) then reset only the sender. This was a controlled USB reset between batches. The board required Wi-Fi provisioning again, supplied by the bench over USB. Its lease stayed the same.
- [The Sense](Restart/ble.txt) kept the previous value OFFLINE. Its first new scan failed. The next attempt connected, subscribed and read an empty value, removing the old identity. [The display](Restart/panel.txt) retained the old value through polls 13–15. Its first successful empty response at poll 16 cleared the old reading. A further connection timeout at 22 left it offline with no reading. At 23 it received sequence 1 from the restarted sender.
- The Pi saved [three readings on boot B](Restart/second.txt). The [SQLite export](Restart/samples.csv) contains two rows numbered 1 and two numbered 2. The boot token separates the keys. Both consumers received all five IDs in their respective boots. The display log has no boot field, so its association comes from the paired trial. Both [Sense](Restart/stop.txt) and [sensor](Restart/sender-stop.txt) confirmed disconnection.
- The display reports a heartbeat after 1.5 seconds without a new log. Poll 21 repeated WAITING at age zero while the next request was pending. The replay checks that exact empty heartbeat as well as the four redraws with aging data. Other recordings retain their existing checks.

To repeat, use `./check.sh wifi coexist-watch` and flash `.build/esp32c6-coexist-watch` from the Wi-Fi project to the sensor. Begin with a freshly booted subscriber and clear the display's previous source before starting. Use the preceding setup with the fixed BLE selector. Run `sensor_trial.py` for two readings, wait for both consumers to see 2 and run the [C6 probe](../../../Bench/README.md#know-which-board-will-change). Provision the same sender, check the lease, obtain its new token with `--probe` and wait for both consumers to clear their old identities. Run three more readings with the **same database** and new token. Let the final value expire, then stop the Sense.

Run `python3 -B Examples/Control/Wifi/Coexist/check_restart.py` for the restart replay and seven altered-input checks. This tests automatic BLE rediscovery and display recovery after Wi-Fi returns. It does not test unattended credential storage, a lease change or persistence of unacknowledged RAM across power loss.
