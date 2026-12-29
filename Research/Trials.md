# Did the recorder keep up?

[Research](README.md) · [Single-owner delivery](Delivery.md) · [Interrupted writes](Storage.md)

## Sensor recovery

A simulated bus stopped answering after a good reading. The initial sampler returned 264 on failure, 259 while absent and 259 even after reconnection. The [updated sampler test](../Examples/Control/Wifi/SamplerTest/README.md) expects 264, 264, then 0. The next start retries cleanup before opening another bus.

In a separate loopback exercise the simulated sensor failed after reading 3 of 8. The receiver already held one row. Resuming kept all three and still reported the sensor failure. A new acquisition then succeeded during the same boot. Check the [receiver recovery cases](../Examples/Control/Wifi/Recovery.md) separately from the bus. A complete archive of three readings still falls five short of the requested batch.

## Receipt time

An earlier estimate of 4.42 seconds per attempt came from whole-job timing. The [instrumented runs](../Examples/RoomMonitor/Trial/Retry.md) separated queue wait, first attempt, backoff and second attempt. On ten slow jobs with a retry, the first attempt averaged 4.424 seconds. One complete job took 9.128 seconds while the longest conversion interval was 4.901 seconds.

Retrying only when the queue was empty reduced duplicate work after late receipts. But when the receiver refused requests before committing, four readings never got a second attempt. Track storage and acknowledgment separately before deciding which retries to skip. The trials used separate boots with different scheduling.

## Offline storage

A [twelve-hour C6 run](../Examples/OfflineStorage/Endurance/README.md) ended with one row per sequence from 1 to 9,112. There were 9,113 sends. The receiver committed one reading and withheld its first receipt. The maximum pending count was 127 of 3,969. The live panel showed 8,855 distinct readings.

The [full queue trial](../Examples/OfflineStorage/Backlog/README.md) preloaded 3,969 synthetic records before acquiring 734 live conversions. The screen showed all 734. The first twelve were refused admission, and the receiver stored only live numbers 13 through 734 along with the preload. The queue eventually drained to zero.

Count conversions, admissions, commits and confirmations independently. Keep the same pending head across uncertain transport outcomes. After an ambiguous local flash mutation, inspect the medium before issuing another append. A [stopped queue snapshot](../Examples/OfflineStorage/Snapshot/README.md) helps distinguish retired payload damage from a broken marker.
