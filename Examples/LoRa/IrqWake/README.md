# Can the radio wake a sleeping XIAO?

[Wio wiring](../../../Hardware/LoRa.md) · [Sleep on a timer](../../TimerWake/README.md) · [Sleep the radio instead](../Sleep/README.md) · [Wake on a packet](../PacketWake/README.md)

Yes. We let the SX1262 time out in receive mode and used its DIO1 signal to wake the ESP from light sleep. This example neither transmits nor reads payloads. It deliberately leaves the switch pin at the SDK's default sleep configuration. A radio timeout proves the interrupt path. For actual reception, see [the GPIO38 comparison](../PacketWake/README.md). No second board is required.

## Try to disprove it

One GPIO wake alone cannot establish which event raised the line. The [receiver](main/main.cpp) checks the following four cases three times per boot. The columns show the observed minimum and maximum microseconds around the ESP sleep call. The time includes software and radio startup. It does not measure interrupt latency.

| How the receiver is configured | What the owner should see | 8 MB S3, 9 per case | 4 MB C6, 3 per case |
| --- | --- | ---: | ---: |
| Route a 150 ms timeout to DIO1 | GPIO wake, line high | 155,180–155,450 | 155,644–156,098 |
| Keep that IRQ enabled in the chip, remove its route to DIO1 | Backup timer wakes ESP, line low | 499,928–500,024 | 499,515–499,602 |
| Route a 300 ms timeout | GPIO wake, line high | 304,597–305,032 | 305,226–305,582 |
| Wait with the task awake until a 150 ms timeout is pending | Service the high line immediately | Sleep skipped | Sleep skipped |

All 48 observations had the radio timeout bit `0x0200` set and DIO1 low after service. The S3 records cover [boot 1](results/s3-b2b-one.txt), [boot 2](results/s3-b2b-two.txt) and [boot 3](results/s3-b2b-three.txt). The [C6 record](results/c6-header-one.txt) came from a single boot. Its USB data and reset requests stopped working after the command. A targeted reset of that USB device on the Linux host restored `SHOW` without losing the report. This recovery depends on the host and device. A power cycle loses the report. See [native USB troubleshooting](../../../Hardware/Power.md#when-a-port-disappears).

## Follow the level and the event

- [Configure the Wio](../Pair/main/radio.cpp) and verify no previous interrupt is pending. Use [GPIO39 on the S3](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/sleep_modes.html#gpio-wakeup-from-light-sleep) or [GPIO1 on the C6](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/system/sleep_modes.html#gpio-wakeup-from-light-sleep). These builds keep the peripheral domain available. Revisit the wake source and pin choice for deep sleep or peripheral power-down.
- Enable high-level GPIO wake and an independent 500 ms timer. Check the level again before sleeping. A line can go high while the task is preparing to sleep. Handle a pending event immediately and check sleep entry itself for failure.
- After a successful sleep, require an unambiguous ESP cause bitmap. Read DIO1 **before** clearing the SX1262 status. Check the IRQ mask and verify the line returns low afterward. When the GPIO route is masked, a backup timer wake can find real work waiting.
- This is a diagnostic with a quiet-channel expectation. A different radio event or unexpected timing fails the experiment. A general receiver needs a policy for unrelated packets, simultaneous causes and failed cleanup. The program accepts one run per reset. The terminal status stays available on USB.

## Repeat

Use `./Examples/LoRa/IrqWake/check.sh` for offline checks. Activate [ESP-IDF](../../../README.md#run-the-checks), keep the [correct antenna](../../../Hardware/LoRa.md) attached and choose the matching carrier. [The bench](../../Bench/README.md) requires private `USB_HOST` and `BOARD_ID`. The following checks both builds and flashes just the selected S3.

```sh
cd Examples/LoRa/IrqWake
./build.sh s3-b2b
./build.sh c6-header
shasum -a 256 -c images.sha256
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$BOARD_ID" --profile sense flash .build/s3-b2b/esp32s3
python3 -B run.py s3-b2b /tmp/s3-irq.txt
```

For the header board flash `.build/c6-header/esp32c6` with `--profile c6` and use `python3 -B run.py c6-header /tmp/c6-irq.txt`. If the read failed after arming, wait until the trial finishes. Use a new output file with `--show` to read the existing response without another reset. That reread is the same run, never an independent observation. Keep initial boot output private.
