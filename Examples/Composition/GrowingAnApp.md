# Growing an air monitor

A C6 takes reading 7. Six older readings still need an acknowledgement from the recorder. Should the round display show 7? Should the HTTPS service get a chance to store it?

Here the answer is yes to both. That decision tells us where to add the next function call. Start with one caller and change one requirement at a time.

## Print six readings

Start with [AirStation](../AirStation/main/main.cpp). Read `observe(scd4x_t& sensor)` first. It borrows the sensor, asks `air::next_reading(sensor)` for a value, reports the native error on failure and prints each success. The caller owns setup and cleanup. I'd keep this in one application file while one caller needs one batch.

## Let a recorder request another batch

Now a WebSocket client can send `START 6` while a display polls HTTP and a BLE subscriber watches the latest reading. Two things are worth separating.

- **Can the sensor run again?** [sample.cpp](../Control/Wifi/main/sample.cpp) owns the I²C handles across calls. It [retries unfinished cleanup](../Control/Wifi/Recovery/Nack.md) before acquiring another device. The caller supplies [one function](../Control/Wifi/main/sample.hpp) that takes a reading by value. The sensor code has no list of consumers.
- **What can readers see?** [History](../Control/Wifi/main/history.hpp) assigns the sequence and updates the latest value before checking for room in the recorder queue. After a fault, starting another batch keeps the previous value and error visible until a fresh reading arrives. A change to that rule should reach HTTP and BLE in one edit.

Keep the wiring easy to find. In [main.cpp](../Control/Wifi/main/main.cpp), `app_main` brings up Wi-Fi, starts BLE after the first lease in this profile, starts the LED deadline task and registers both routes on one HTTP server. Then the main task **becomes the sampler**. The `/control` handler admits a batch and wakes it. The sampler calls `sample(count, publish)` and passes the result to `recorder.finish(status)`. HTTP `/latest` reads a snapshot. The [BLE adapter](../Control/Wifi/main/ble_latest.cpp) handles subscriptions and notifications.

### What if the access point is absent at startup?

Trace [`bench_wifi_start`](../components/bench_wifi/bench_wifi.cpp) before borrowing the startup sequence. It waits for the first lease. In this particular example the recorder starts each batch over the network, so the wait fits. If BLE or sampling has to work on a cold boot without Wi-Fi, that call cannot sit ahead of it on the only startup task. Test booting with the access point absent separately from losing Wi-Fi mid-batch.

## Offer every fresh CO₂ value to HTTPS

Where would you add the call? Taking `recorder.front()` would give the uploader the oldest unacknowledged reading. Acknowledging it would remove someone else's row. Reading 7 never entered that queue.

Instead, change the one caller that sees every success. Here is the [actual edit](../Control/Wifi/Upload/compose.patch) to the publisher.

<!-- excerpt: ../Control/Wifi/Upload/compose.patch -->
```diff
 void publish(history::Reading reading) {
+    unsigned sequence;
     {
         const std::lock_guard lock{commands.mutex};
         recorder.offer(reading);
+        sequence = recorder.latest().item->sequence;
     }
 #if CONFIG_BT_NIMBLE_ENABLED
     publish_snapshot();
 #endif
+    upload::offer(sequence, reading.ppm);
 }
```

Why is the optional safe to dereference? `offer` just populated it, even on overflow, and the lock still covers the copy. Both transports run outside that lock.

A synchronous PUT here would hold up the next conversion. The [upload worker](../Control/Wifi/Upload/main/upload.cpp) starts once before the server. Two jobs can wait while one runs. A full queue counts and drops the new offer immediately. The worker shares [one HTTPS attempt](../HttpsSample/main/transfer.hpp) with the [standalone client](../HttpsSample/main/main.cpp). It checks whether the destination changed before retrying. Changing that decision leaves the sampler and the recorder alone.

## Prove the split earns its cost

From the repository root, run the [history tests](../Control/Wifi/check.cpp), [worker tests](../Control/Wifi/Upload/check.cpp) and archived replays without hardware.

```sh
./Examples/Control/Wifi/check.sh
SANITIZE=1 ./Examples/Control/Wifi/Upload/check.sh
```

- Pause recorder acknowledgements. [SQLite](../Control/Wifi/Upload/results/Slow/history.txt) missed 7 and 8. [HTTPS](../Control/Wifi/Upload/results/Slow/peer.txt) received all twelve.
- Stall the worker. [HTTPS](../Control/Wifi/Upload/results/Stall/peer.txt) missed 4. [SQLite](../Control/Wifi/Upload/results/Stall/history.txt) kept all five.

These checks replay two separate board runs. Neither path guarantees delivery. If every reading must survive a reboot, both RAM queues fall short.

**Try deleting the capability.** With ESP-IDF set up, `./check.sh wifi coexist` builds the C6 app with HTTP, WebSocket and BLE alone. The [upload build](../Control/Wifi/Upload/build.sh) patches a copy to keep both examples runnable.

In your own app, edit the caller directly. Removing uploads means dropping the worker startup, publisher additions, `UPLOAD` command, clock setup and [upload build dependencies](../Control/Wifi/Upload/main/CMakeLists.txt). Clearing the destination leaves the worker allocated. The worker requests an 8,192-byte stack and the [measured upload image](../Control/Wifi/Upload/README.md#mcu-cost) added 107,920 bytes over the matched baseline.

## Rebuild from just the inputs

Try this before deciding that an example is easy to move. Start in the workspace root with [the SDK activated](../../README.md#run-the-checks). The reference build supplies the cached sensor driver. The second command uses a fresh temporary directory and disables the component manager there.

```sh
./check.sh wifi coexist
./Examples/Composition/check_sensor_build.sh
```

Two omissions in a first attempt had very different symptoms.

| What was left behind | What happened | What to check in your application |
| --- | --- | --- |
| [snapshot.hpp](../AirStation/snapshot.hpp) | Compilation failed. [The BLE publisher](../Control/Wifi/main/ble_latest.cpp) includes [bench.hpp](../AirBle/main/bench.hpp), which includes [wire.hpp](../AirBle/main/wire.hpp), which needs the snapshot. | Follow the dependencies of the code you take, including headers used by its headers. |
| [sdkconfig.defaults.esp32c6](../Control/Wifi/sdkconfig.defaults.esp32c6) | The app linked for 2 MB with 32 KB MMU pages. Its binary was 1,320,640 bytes. | Check generated `sdkconfig`, flash size and partition layout even when the chip name is right. |

With both inputs restored the [isolated build](check_sensor_build.sh) selected 4 MB and 64 KB pages. The application binary (1,320,656 bytes), ELF, bootloader and partition table each matched the reference byte for byte. We compared the `coexist` profile on 15 December 2026 with ESP-IDF 6.1.1, Espressif GCC 15.2.0 and the [locked SCD4x 0.3.0 driver](../Control/Wifi/dependencies.lock.esp32c6). The application SHA-256 was `7c3da6968ac115e45eb5850ecc5add09becca295613a9b0f43cbb90e52d718cd`. This check builds only. Neither the 2 MB configuration nor this comparison adds a device run.
