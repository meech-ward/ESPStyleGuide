# Drop Wi-Fi with a WebSocket still open

**14 December 2026.** The Pi committed the first SCD40 reading of each batch and kept the WebSocket open without acknowledging it. We dropped Wi-Fi on the sender. The old socket timed out in all three runs. After a 250 ms delay the first reconnect succeeded each time. The Pi verified the same boot, read the oldest item again, confirmed a duplicate in SQLite and then acknowledged it. All [18 rows](samples.csv) survived exactly once.

| Pi receiver | Sensor USB | Display USB | Probe time | HTTP result on the panel |
| --- | --- | --- | --- | --- |
| [95–100](flow1.txt) | [Drop 1](flow1-usb.txt) | [583–613](flow1-panel.txt) | 3,002 ms | Polls 587–588 held 94 OFFLINE. Poll 589 returned LIVE with 96. The panel skipped 95. |
| [101–106](flow2.txt) | [Drop 2](flow2-usb.txt) | [616–651](flow2-panel.txt) | 3,002 ms | Poll 624 retained 101 OFFLINE. Poll 625 recovered with the same ID. |
| [107–112](flow3.txt) | [Drop 3](flow3-usb.txt) | [652–686](flow3-panel.txt) | 3,000 ms | Poll 659 retained 107 OFFLINE. Poll 660 recovered with the same ID. |

Probe time includes the deliberate 1.5 s wait before asking for progress and the socket timeout. It does not measure the duration of the Wi-Fi outage. Each batch ended STALE on the panel. The logs establish firmware state and SPI completion. A [separate guided test](../../../AirDisplay/README.md#guided-touch-and-color-check) checked the panel and touch input.

## Run it

1. Follow the [two-C6 setup](../../../AirStation/History/scd40/README.md#run-on-an-isolated-bench) through display setup, stopping before any sample commands. Use one 4 MB XIAO ESP32-C6 with the SCD40 and one with the round display. The builds were `./check.sh wifi sensor` and `./check.sh display panel` with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off. Each log includes the verified ELF digest.
2. Put [flow.py](../flow.py), [exercise.py](../exercise.py) and [sensor_trial.py](../sensor_trial.py) together on the Pi. Keep the display polling `/latest` and record both USB consoles. Set `IP` to the sensor's address and `BOOT` to its token from `python3 exercise.py "$IP" --probe`. Keep other WebSocket controllers closed.
3. Run `python3 -Bu flow.py "$IP" --expected-boot "$BOOT" --db data.sqlite --count 6`. At `DROP NOW` promptly send `DROP` once to the **sensor** USB console. Keep its lease stable. Wait for PASS and a stale display, then repeat twice using the same database and boot. The receiver retries the connection at most four times. It never resends START.

## Check the evidence offline

From the workspace root run `python3 -B Examples/Control/Wifi/check_flow.py` and `python3 -B Examples/Control/Wifi/test_flow.py`. The [replay](../check_flow.py) rebuilds one scratch database and compares it with the Pi export. The [host tests](../test_flow.py) also exercise failed handshakes, a closed socket, a stale controller and retry exhaustion. Use `python3 flow.py --replay FILE` from the parent directory for one new receiver log.

The sender USB excerpts keep only the drop result, disconnect event and redacted lease in observed order. The panel excerpts include 102 consecutive polls within three windows and five redraws. Each source boot annotation comes from the paired receiver. We removed the stale prefix through a broken line at poll 582 in run one and a partial line at 615 in run two. All complete DISPLAY rows in the listed windows remain.

## Shared snapshot retest

After moving [the snapshot](../../../AirStation/snapshot.hpp) into shared C++ code, we rebuilt and flashed the display and Wi-Fi sender. On a fresh boot use the same Pi setup, run `python3 -Bu sensor_trial.py "$IP" --expected-boot "$BOOT" --db final.sqlite --count 2` and wait for the second value to become stale. Repeat the active interruption with `flow.py`, six readings, and the same database and boot.

The [first two readings](final-first.txt) reached the display and the Pi. The [active receiver](final.txt) then stored all six readings numbered 3–8 around the [radio disconnect](final-usb.txt). The [panel](final-panel.txt) kept reading 2 offline at polls 27–28 and returned to LIVE with 4. Its capture retains application display events. The two HTTP timeouts correspond to the two offline polls. The [eight-row history](final.html) includes reading 3.

Together the four interrupted batches delivered 24 of 24 readings to the Pi. The two display builds observed 22 of those 24. This counts distinct sample IDs within each boot. Run `python3 -B Examples/Control/Wifi/check_flow.py` from the workspace root for all four trials.
