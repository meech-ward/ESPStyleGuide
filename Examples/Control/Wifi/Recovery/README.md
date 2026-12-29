# Sensor and BLE recovery on three boards

[Compare an ordinary batch with a real I²C error and failed stop](Nack.md) · [Receiver design](../Recovery.md)

**In each run SQLite held five real SCD40 readings and no missing IDs. Four more requested readings never got an ID.** The [receiver](../Recovery.md) kept a record even of the batch that produced nothing. Both the round display and the BLE subscriber retained the fault until the next good reading.

| Trial | History | Pi | Sensor C6 | Display C6 | S3 Sense |
| --- | --- | --- | --- | --- | --- |
| Run 2 | [Report](Run2/history.html) | [Receiver](Run2/receiver.txt) | [Sender](Run2/sender.txt) | [51 polls](Run2/panel.txt) | [Final revision](Run2/sense.txt) |
| Run 1 | [Report](Run1/history.html) | [Receiver](Run1/receiver.txt) | [Sender](Run1/sender.txt) | [47 polls](Run1/panel.txt) | [Previous revision](Run1/sense.txt) |

## What happened on 14 December 2026

The dedicated 4 MB XIAO C6 served the SCD40 over HTTP, WebSocket and BLE. A second 4 MB C6 ran the round display. The 8 MB XIAO S3 Sense subscribed to BLE. The Pi ran [trial.py](trial.py) with the [ordinary receiver](../exercise.py). Firmware used ESP-IDF 6.1.1, Espressif GCC 15.2.0 and GNU C++26. Each device log starts with its verified ELF digest. Both C6 images stayed the same. The Sense changed from `d56ed697` in run 1 to `079d0984` in run 2.

The [test build](faults.cpp) injected two sensor read timeouts and two local BLE submission failures per run. The SCD40 remained connected. Each run started with a fresh sender boot and completed all three attempts on that boot.

| Attempt | First ID | Requested | Produced | Stored | Outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 1 | 4 | 2 | 2 | The receiver disconnected after committing ID 1 before ACK. Error 263 left two rows pending. START was refused until resume reconciled the duplicate and saved ID 2. |
| 2 | 3 | 2 | 0 | 0 | Error 263 recurred. Both transports retained ID 2 and its fault. |
| 3 | 3 | 3 | 3 | 3 | A fresh ID 3 restored LIVE. IDs 4 and 5 followed. |

No FIFO drops occurred. The sender's acquisition timestamps put readings 2 and 3 **13.660 seconds apart in run 1 and 13.710 seconds apart in run 2**. This interval includes stopping and restarting batches, network operations and the next conversion. The wrapper delayed each injected timeout by 2.2 seconds. These figures cannot predict the timing of a physical cable failure.

### Display and HTTP

In both runs, the panel logged SENSOR for ID 2 as its reported age advanced from 3 to 13 seconds. The panel logs state, ID and age. It does not log the numeric values painted on the screen.

**Run 2** completed 51 polls without HTTP timeouts. Polls 13–21 held SENSOR continuously. Poll 22 showed LIVE with ID 3. ID 5 was still LIVE at age 11 seconds on poll 38 and STALE at 12 seconds on poll 39.

**Run 1** completed 47 polls. It logged SENSOR at polls 12–17 and 19. Poll 18 temporarily showed OFFLINE with the same ID. The next LIVE was ID 3 at poll 20. Four unplanned HTTP timeouts each recovered on the next poll.

| Timeout poll | Retained ID | Next poll |
| --- | ---: | --- |
| 9, connection setup | 1 | LIVE 2 |
| 18, waiting for data | 2 | SENSOR 2 |
| 31, waiting for data | 5 | LIVE 5 |
| 35, waiting for data | 5 | STALE 5 |

Four redraws repeated the last poll number while a request was pending in run 1. Neither capture identifies what caused the timeouts or why they did not recur.

### BLE delivery

In each run the sender rejected local submission 2, for ID 2, and submission 4, for the first fault. Each rejection was followed by a GATT submission for the retained state. The Sense received seven notifications in order. The three reports of ID 2 contained the same measurements with increasing ages. The last two carried error 263.

| Trial | ID 2 ages, ms | ID 5 timer STALE, ms | ID 5 GATT reread STALE, ms |
| --- | ---: | ---: | ---: |
| Run 2 | 109, 2,869 and 7,684 | 12,024 | 12,074 |
| Run 1 | 119, 2,849 and 7,559 | 12,039 | 12,099 |

These ages come from the consumer's state. They cannot measure radio transit time between devices with separate clocks. The Sense stopped with two reads and zero recorded drops each time. The sender advertised again. Run 2 also captured the sender's final counters. Seven updates were queued, two submissions failed, and none were skipped or superseded. Run 1 captured only part of the counter line, so its retry evidence comes from the two rejection logs, GATT submissions and subscriber observations.

## Repeat on the isolated bench

1. Use the [combined setup](../Coexist/README.md#repeat-on-an-isolated-test-network) with `./check.sh wifi coexist-faults`, `./check.sh display panel` and `./check.sh air-ble sense`. Flash each verified profile with its partition table. The sender image is under `Examples/Control/Wifi/.build/esp32c6-coexist-faults`. Only this profile links [these wrappers](faults.cpp). Start with a fresh boot to reset the injection counters.
2. Provision both C6 boards. Collect all three USB logs. Set the display's SOURCE to the sensor and tell the Sense `WATCH a17c0001`. Wait for the initial empty read and display WAITING. Keep other command clients closed.
3. On the Pi, keep `exercise.py` beside the `Recovery` directory and run `python3 -Bu Recovery/trial.py "$IP" --db history.sqlite` with a new database. Capture stdout. Wait for the display and Sense to expire ID 5 and for the Sense to reread it. Send STOP to the Sense, observe the sender restart advertising and clear the display source.
4. Save the database, receiver output and device transcripts together. Strip addresses, provisioning and USB identifiers before sharing. The archived text retains the application events, GATT submit diagnostics and display timeouts. It omits unrelated server socket-close warnings, radio status, partial lines and GAP configuration diagnostics.

## Verify the evidence

From this directory run `python3 -B replay.py` and `python3 -B test_replay.py`. The workspace's `./check.sh host` runs both scripts for both trials. Offline replay reconstructs the tables from the ATTEMPT and SAVED lines, checks the reported payloads across the three consumers where available and regenerates each HTML report byte for byte. It checks a digest of the transcripts independently of those comparisons. The damage suite alters and removes events, changes the rendered report, substitutes the previous Sense image and tries an unrelated database.

With the original Pi database copy, run `python3 -B replay.py --run Run2 --db /path/to/history.sqlite`. Substitute `Run1` for the first trial. This read-only comparison passed for both copies. Fresh runs can have different timings and must retain their own boot and firmware identities.
