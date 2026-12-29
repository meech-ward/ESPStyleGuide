# What happened while USB was gone?

[Sleep and power](../../Hardware/Power.md) · [Radio wake](../LoRa/Sleep/README.md)

The ESP sleeps on a timer. The host asks for the report after the board has finished. No network, radio, screen or sensor driver is required. The attached Wio and L76K can remain powered. This is a timing experiment.

## Is it time to do the work?

**Recheck an absolute deadline after wake.** On our 8 MB S3, the first request for 100 ms returned after 91.555 ms. When we started with a full second, the first return was still 8.444 ms early. The timer was the only reported wake source in both cases. [Try the C++ caller](Deadline/README.md) with the recorded timings. The lesson keeps the original due time and bounds the number of extra waits. See [what happened on six boots](Deadline/README.md#what-changed-when-the-retry-ran-on-hardware) when the second wake was early too.

On each ordinary run the ESP slept lightly three times, then entered deep sleep three times. We changed only the order of the light sleeps in the reverse run. The table gives **elapsed minus requested**, in microseconds. Negative means early. The links go to the application records.

| Board and build | 100, 500, 1,000 ms | 1,000, 500, 100 ms | Deep sleep excess including startup, both runs |
| --- | --- | --- | --- |
| 8 MB S3 kit | [−8,445 / −64 / +40](results/sense-run.txt) | [−8,444 / −68 / +32](results/sense-reverse.txt) | 93,723–93,908 µs |
| 16 MB S3 Plus | [−8,442 / −63 / +35](results/plus-run.txt) | [−8,444 / −63 / +35](results/plus-reverse.txt) | 93,959–94,088 µs |
| 4 MB C6 | [−610 / −480 / −406](results/c6-run.txt) | [−601 / −485 / −403](results/c6-reverse.txt) | 75,797–75,892 µs |
| 8 MB S3 kit with `CONFIG_PM_SLP_IRAM_OPT=y` | [−296 / +35 / +33](results/iram-run.txt) | [−288 / +40 / +36](results/iram-reverse.txt) | 94,318–94,385 µs |

One trace per order per build on ESP-IDF 6.1.1, GCC 15.2, `-Os`, USB power. There was no external time reference. Each deep sleep requested 500, 1,500 or 3,000 ms. The app samples `esp_timer_get_time()` around light sleep. For deep sleep it subtracts the saved pre-entry `gettimeofday` reading from a fresh reading in the next boot. That includes startup. The app never synchronizes that clock. The uptime field records a different clock that restarts at boot. [Clock choices and limitations](../../Hardware/Power.md#the-two-clocks).

### Does moving sleep code into IRAM help?

For this S3, yes, on the **first** light sleep. IDF 6.1.1 [starts with a different wake overhead estimate](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_hw_support/sleep_modes.c#L155-L161) for the two builds, [uses it in the timing adjustment](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_hw_support/sleep_modes.c#L1522-L1557) and [updates it after waking](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp_hw_support/sleep_modes.c#L1745). The observed order effect is consistent with that code. The C6 measurements show why a fixed 8 ms correction would be a poor default.

| 8 MB S3 | Application .bin | Linked DIRAM | Separate IRAM region |
| --- | ---: | ---: | ---: |
| Ordinary | 161,376 B | 47,312 B | 16,384 B |
| Sleep optimization | 161,360 B | 53,211 B | 16,384 B |

The option cost 5,899 bytes of shared internal memory in these maps. The flash image alone missed that cost. These figures describe linking. Check runtime heap, deadline misses and power on the actual application before choosing the option.

## A bounded restart

Read [the plan](main/plan.hpp) and [the application](main/main.cpp) together. Only a new USB command can start the series. Each deep-sleep handoff saves a run ID, next sample index and a guard in RTC memory. The next boot consumes the index before it can arm another wake. The app accepts a valid record only on a deep-sleep reset with the expected timer bit from `esp_sleep_get_wakeup_causes()`. A normal reset starts idle. The XOR guard checks for simple corruption in the two control fields. It neither covers the observations nor authenticates anything.

`DAMAGE` flips a guard bit before a single deep sleep. The [C6](results/c6-damage.txt), [Plus](results/plus-damage.txt) and [S3 IRAM build](results/iram-damage.txt) stopped on the first return. See also the [earlier ordinary S3](initial/results/sense-damage-1.txt). Automatic re-entry with a corrupt counter can make an otherwise healthy device hard to recover.

### What a missing report means

- The [pilot](initial/results/pilot.txt) included an unexpected line. The [earlier image](initial/images.sha256) also produced [a C6 capture](initial/results/c6-incomplete.txt) that ends immediately after arming. There is no observation of what woke it. These are negative fixtures. The earlier normal runs belong to revision `c168d0e`.
- During this batch the Deck still listed both the C6 and Plus while USB reset returned a broken pipe. The Plus could still answer a data request. Replugging just those boards restored control. Both completed the series above. See [native USB recovery](../../Hardware/Power.md#when-a-port-disappears).
- The current image holds its report for `SHOW`. In [this partial response](results/truncated.txt) the final row arrived but the image identity was incomplete. We requested a whole report again with the same launch ID. The checker rejects a partial or unrelated reply. The table uses complete reports, so it cannot establish a USB success rate.

## Reproduce

Run `./Examples/TimerWake/check.sh` from the workspace root without devices. It checks the C++ plan, archive hashes, recovery cases, timing sanity bounds and [host deadline policy](Deadline/README.md). The bounds in [the replay](replay.py) catch gross mistakes. They are not a precision specification.

With the [workspace SDK active](../../README.md#run-the-checks), build all four profiles to compare [image digests](images.sha256). The `sense` bench profile selects an 8 MB S3 even with the kit's Wio fitted.

```sh
cd Examples/TimerWake
./build.sh sense
./build.sh sense iram
./build.sh c6
./build.sh plus
shasum -a 256 -c images.sha256
for dir in .build/sense/esp32s3 .build/iram/sense/esp32s3; do
    wc -c "$dir/timer_wake.bin"
    python3 -m esp_idf_size --format json2 "$dir/timer_wake.map"
done
```

For one physical run export `USB_HOST` and `BOARD_ID` from your private [USB inventory](../Bench/README.md). Flashing replaces the selected ESP application. Keep a way to replug it. Use fresh output paths.

```sh
python3 -B ../Bench/bench.py --host "$USB_HOST" --id "$BOARD_ID" --profile sense flash .build/sense/esp32s3
python3 -B run.py sense run /tmp/light-first.txt
python3 -B run.py sense reverse /tmp/light-reverse.txt
python3 -B run.py sense damage /tmp/light-damage.txt
```

For the IRAM comparison flash `.build/iram/sense/esp32s3` and add `--iram` to every run. For the C6 use `c6` with `.build/c6/esp32c6`. For the Plus use `plus` with `.build/plus/esp32s3`. If only the report was lost, leave the device powered and **before another reset** run `python3 -B run.py sense run /tmp/reread.txt --retrieve /tmp/light-first.txt` with the same profile, mode and options. This keeps the three launch rows and takes one entire new reply. It cannot recover a lost launch ID.
