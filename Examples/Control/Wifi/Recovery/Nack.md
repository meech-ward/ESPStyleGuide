# Can the sampler recover when even STOP fails?

**Yes, on the same boot.** The C6 retained its driver handle after a read and cleanup both failed with `ESP_ERR_INVALID_RESPONSE` (264). Before starting the next acquisition the [sampler](../main/sample.cpp) retried the pending STOP, released the device and bus, and opened a new batch. The next three SCD40 measurements reached SQLite, BLE and the round display.

This test exercises the ESP-IDF I²C controller and the managed driver. The sensor stayed connected and powered. The [bench-only code](nack.cpp) checked that address `0x63` was unoccupied, redirected the **local** I²C device handle there, then restored `0x62` after the first failed cleanup. It passed the real driver's status through at every step. A disconnected sensor, a held-low bus, a missing pull-up or a power cycle may behave differently.

## What the three boards reported

14 December 2026. ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26, a 4 MB XIAO C6 with SCD40, a second 4 MB C6 with round panel, the 8 MB Sense as BLE subscriber and the Pi as receiver. The two trials used separate sender boots. Within each trial both batches ran without resetting the sender.

| Profile | C6 image | Requested / saved | ID 2 to 3 | Evidence |
| --- | ---: | ---: | ---: | --- |
| Ordinary `coexist` | 1,320,480 B | 5 / 5 | 6.510 s | [Sensor](Normal/sender.txt) · [Pi](Normal/receiver.txt) · [Panel](Normal/panel.txt) · [BLE](Normal/sense.txt) |
| `coexist-nack` | 1,322,240 B | 7 / 5 | 8.600 s | [Sensor](Nack/sender.txt) · [Pi](Nack/receiver.txt) · [Panel](Nack/panel.txt) · [BLE](Nack/sense.txt) |

Both runs stored five consecutive IDs with zero queue drops. Only the attempt records explain the two additional requests that produced no measurement. The acquisition intervals include normal stop, restart, network operations and conversion. The difference between these single runs is not a timing bound.

| Step on the C6 | Observed duration | Outcome |
| --- | ---: | --- |
| Probe unused address | 232 µs | `ESP_ERR_NOT_FOUND` (261). A timeout or a reply skips the test. |
| Read after ID 2 | 1,058,313 µs | Three failed transfers including the driver's own recovery attempts |
| First cleanup | 1,048,979 µs | Three more failed transfers. The sensor handle stayed live. |
| Restore local address | 51 µs | The real SCD40 was still measuring. |
| Retry cleanup on the next START | 509,128 µs | Acknowledged STOP on the retained handle, then release succeeded. |

The six failed transmit calls took **200–597 µs each**. The enclosing driver operations took over a second each, including driver waits and logging. Keep these calls off the HTTP and BLE tasks. Separate the immediate error from the owner's obligation to finish cleanup.

The panel reported SENSOR with ID 2 at polls 14–18. Poll 19 reported LIVE with ID 3. The Sense saw the error with ID 2 at a reported age of 2,129 ms. The fresh ID 3 cleared it. Six successful notification submissions corresponded to six observed notifications, including the fault. The latest value still aged to STALE and a subsequent GATT read preserved its age. The panel log records state, ID and age. Compare numeric measurements using the receiver and BLE transcripts.

## Repeat

1. Use the [three-board setup](README.md#repeat-on-the-isolated-bench) with just the SCD40 on the dedicated C6 bus. Build `./check.sh wifi coexist` and `./check.sh wifi coexist-nack`. Use the corresponding `esp32c6-coexist` or `esp32c6-coexist-nack` build under the Wi-Fi project's `.build` directory. The NACK profile is for this single-device bench only.
2. Start with the ordinary image, a fresh sender boot and a new database. Start USB capture on all devices. The display uses `SOURCE <sender IPv4>`. For the ordinary sender run `python3 -B exercise.py "$IP" --probe` on the Pi and use the low eight hex digits of the boot token in the Sense's WATCH. Wait for WAITING on both consumers.
3. From the Pi directory containing [exercise.py](../exercise.py) and [Recovery/nack_trial.py](nack_trial.py), run `python3 -Bu Recovery/nack_trial.py "$IP" --normal --db normal.sqlite`. Expect batches of two and three. Keep recording through STALE and the follow-up read. Send STOP to the Sense, check the sender counters and clear the panel source.
4. Repeat with a fresh NACK image and `WATCH a17c0001`. Run `python3 -Bu Recovery/nack_trial.py "$IP" --db nack.sqlite`. The first request for four fails after two samples. Check the six failed transfers, read and stop errors, restoration and successful retry in the sender log. Verify the next three stored IDs and compare the same boot across the two batches. The Pi alone cannot prove the bus failed.
5. Reflash the ordinary profile after the test. The [host cases](../SamplerTest/README.md) also exercise an occupied alternate address, a probe timeout and a failed address change.

From this directory run `python3 -B replay_nack.py` and `python3 -B test_replay_nack.py` for the archived trials. With a matching original database, append `--run Nack --db /path/to/nack.sqlite` or `--run Normal --db /path/to/normal.sqlite` to the replay. For a separate test of failed BLE submissions, retrying an empty batch and reconciling a lost acknowledgement, see [the two injected runs](README.md).
