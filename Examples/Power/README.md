# Energy per confirmed effect

**The [PowerBread reader](#powerbread-v3) ran on a physical meter.** See the [output switch and repeated handshake](#first-meter-session) before collecting a trace. The [calculator fixture](synthetic.csv) uses synthetic data. Energy per radio delivery remains unmeasured.

```sh
./Examples/Power/check.sh
python3 -B Examples/Power/energy.py Examples/Power/synthetic.csv --max-gap-us 2000 --confirmed-effects 2
```

## Prepare one run

- Export a complete window with the header `time_us,voltage_v,current_ma`. Use strictly increasing nonnegative integer microseconds, positive volts and nonnegative milliamps sampled together. This calculator measures load consumption. It rejects negative current, including reverse flow. Zero current is valid.
- Set `--max-gap-us` to the largest acceptable interval for the acquisition. The [calculator](energy.py) stops on empty rows, missing fields, nonfinite values, repeated or reversed times and intervals above the limit. A dropped sample within that limit or a missing beginning or end requires an independent check of the capture window.
- Set `--confirmed-effects` to the number of unique effects independently observed at the receiver in the **same window**. Include retries in the measured time. Count each accepted identity once. In the [LoRa restart example](../LoRa/Delivery/README.md#follow-reading-4), the receiver recognizes the repeated reading as one effect, even when it issues another receipt. If nothing was confirmed, pass `0`. If the count is unknown, resolve it before reporting a ratio.

## Check the arithmetic

Multiply voltage by current at each timestamp. Average the two endpoint powers for each interval, multiply by elapsed seconds and sum. In the synthetic file the powers are 4, 12 and 8 mW. The intervals contribute 0.008 mJ and 0.020 mJ. The total is **0.028 mJ**, or **0.014 mJ per effect** for two confirmations. The largest sampled current is 4 mA.

The JSON report keeps total energy when the count is zero and returns `null` for `mj_per_confirmed_effect`. Integration covers only the first through last timestamp and assumes linear power between samples. A sampled peak can miss short bursts. Check sample rate, clipping, calibration and window alignment before comparing runs.

## PowerBread v3

The [meter procedure](../../Hardware/Power.md#xiao-powerbread) starts with a separate XIAO running the [instrument firmware](https://github.com/nicho810/XIAO-PowerBread/releases/tag/v3.0.0). Use the [binary protocol](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/docs/XPB_BINARY_PROTOCOL_V1.md). In v3.0.0 the [sensor driver](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/INA3221Sensor/INA3221Sensor.cpp#L78-L88) reads shunt voltage in millivolts. [Text mode 0](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/rtos_Tasks/serialTask.cpp#L22-L27) multiplies it by 1,000 while displaying an mV label. The binary path converts it to volts.

**Instrument preflight.** The v3.0.0 C6 merged image `XPB_XIAO-ESP32C6-firmware-merged.bin` matched the [release metadata](https://api.github.com/repos/nicho810/XIAO-PowerBread/releases/tags/v3.0.0) at 649,744 bytes and SHA-256 `9f6c0e00d5cf89ffac2bc220b9775b66ed258a25098153e3a8bcf7a71d80553d`. Offline `esptool image-info` identified a 4 MB C6 bootloader and a C6 application at `0x10000` reporting `v5.4.1-849-g28980b62c9`. This version belongs to the vendor's meter image. The examples under test retain their own ESP-IDF builds. Use the correct merged image for the controller.

## Take a trace

The [reader](powerbread.py) has three operations. Only `capture` opens a port. Run that command on the USB host with pyserial 3.5 after verifying the meter identity, firmware and port. Use a fresh folder. The example requests 501 frames, about five seconds between the first and last at nominal cadence. Keep the original binary.

```sh
out=$(mktemp -d)
python3 -B Examples/Power/powerbread.py capture --port "$METER_PORT" --samples 501 > "$out/run.xpb" &&
python3 -B Examples/Power/powerbread.py inspect "$out/run.xpb" --samples 501
```

`inspect` reports the configured shunt in milliohms, min/max bus volts and signed shunt microvolts per channel, elapsed device time and the largest interval. Inspect an unloaded trace before connecting a known load. Verify the measured rail, physical shunt and acceptable interval independently. A negative offset can be useful diagnostic evidence. Keep it intact.

For a **separate loaded trial**, use the observed channel and physical shunt marking. Set `MAX_GAP_US` before the trial based on the cadence you can accept. The synthetic calculator's 2,000 µs limit would reject even a normal 10,000 µs frame interval. Run these offline commands on the loaded capture.

```sh
python3 -B Examples/Power/powerbread.py convert "$out/run.xpb" --samples 501 \
    --channel "$CHANNEL" --shunt-mohm "$SHUNT_MOHM" --max-gap-us "$MAX_GAP_US" > "$out/load.csv" &&
python3 -B Examples/Power/energy.py "$out/load.csv" --max-gap-us "$MAX_GAP_US" \
    --confirmed-effects "$CONFIRMED_EFFECTS"
```

`convert` checks the selected shunt against the configuration and computes `current_ma = 1000 × shunt_V / shunt_Ω`. It uses the meter's millisecond timestamps converted to microseconds. It keeps repeated values and rejects negative load current, invalid voltages, timestamps that repeat or run backward, and excessive gaps. Start a new capture after a reset or timer wrap. A matching frame count cannot establish that the application workload started and finished inside this window.

## First meter session

On 21 December 2026 UTC the 4 MB XIAO ESP32-C6 that previously drove the round display ran the instrument image above. A Linux USB host ran the Python reader with pyserial 3.5. We verified the C6 identity and capacity before writing the merged image at offset zero. The image descriptor reported ELF digest `53a162c821df2b2b4ca6a148b9b6e472191282ec457e9080f6116e4111298c52`. The physical board revision and resistor markings were unknown.

**A working USB connection can coexist with two dead output rails.** The first 501 frames had zero bus voltage on both channels. Switching on the small slide switch beside the LCD brought up both outputs without stopping the meter. Nothing was attached to either output.

| 3,001-frame capture | A, V | B, V | Elapsed, ms | Frame spacing, ms | Intervals exactly 10 ms |
| --- | --- | --- | --- | --- | --- |
| [Before the switch](results/zero.xpb.gz) | 0 | 0 | 30,003 | 4–24 | 2,989 / 3,000 |
| [Outputs enabled](results/idle.xpb.gz) | 4.888–4.936 | 3.304 | 29,992 | 4–25 | 443 / 3,000 |

Use device time when integrating and verify the longest gap. Both captures averaged close to 100 frames per second. A 10 ms gap limit would reject both. We have no independent count of sensor conversions and cannot attribute the change in spacing to a particular task. Both traces reported 50 mΩ for each configured shunt. A reported zero shunt drop throughout. B reported 0–40 µV even with no load. These readings establish the channel order and observed idle offset. A load is needed to check the current scale.

### When the second frame is another configuration

The first four short and long captures succeeded. One subsequent attempt failed with an unexpected frame type, then three more succeeded. No raw bytes survived that failure. Two out of ten additional attempts failed the same way, so we recorded the exact bytes read and commands written during a separate experiment. Each attempt requested 51 data frames on a single meter with the outputs on and no load. In each group of 20 we either reopened USB each time or kept the port open and started a new session.

| Reader | USB port | Completed | Repeated CONFIG before first sample |
| --- | --- | --- | --- |
| Original at `71e85eb` | Reopened | 16 / 20 | 4 |
| Original | Kept open | 17 / 20 | 3 |
| [Updated reader](powerbread.py) | Reopened | 20 / 20 | 3 |
| Updated reader | Kept open | 20 / 20 | 6 |

All seven recorded failures began with the same pattern. After acknowledging a valid 14-byte configuration, the old reader asked for 25 bytes of data. It got **another copy of the 14-byte configuration and 11 bytes of the first measurement**. This proves what reached the reader. It does not establish what delayed the acknowledgement or caused the repeat.

The [firmware](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/xpb_protocol/xpb_protocol.cpp) can send the configuration up to three times. The reader now checks the header before committing to the measurement length. It acknowledges up to two byte-identical retries before data. A changed configuration, a third retry, a late configuration or a malformed measurement stops the trial. This keeps duplicate handshakes out of the CSV without skipping bytes inside a trace.

[Replay](test_hardware.py) checks the [80 sessions](results/sessions.jsonl.gz) and both long traces. Each compressed JSON line has the version, port policy, trial number, host elapsed time, commands with byte offsets, base64 input bytes and any failure. Failed sessions end at the last byte read. Replay checks that they remain incomplete. Run `./Examples/Power/check.sh` from the workspace root. To inspect one recording separately, decompress it to a fresh file and use `inspect`.

```sh
out=$(mktemp -d)
gzip -dc Examples/Power/results/idle.xpb.gz > "$out/idle.xpb"
python3 -B Examples/Power/powerbread.py inspect "$out/idle.xpb" --samples 3001
```

### What if the recorder closes without STOP?

**After the fix, 80 of 80 attempts obtained a new 21-frame recording on the first reopen.** The host closed only its USB serial port. The C6, meter and USB cable stayed connected. No load was attached. We used the same v3.0.0 image as above.

The [experiment](interrupt.py) closes the port either immediately before sending the first CONFIG acknowledgement, or after ten complete readings and eleven bytes of the next. In both cases the old reader loses the port before its cleanup can send STOP. The new reader opens the port after a requested 0, 600, 1,200 or 1,800 ms pause, clears the input buffer and starts from scratch. Each pass uses all eight combinations. A second reopen after a failure is recorded separately and earns no credit in the table.

| Reader and USB trace | Closed before ACK | Closed mid-sample | Extra STARTs on successful reopens |
| --- | --- | --- | --- |
| [Original, `f541328`](results/cut-initial.jsonl.gz) | 4 / 8 | 8 / 8 | 0 |
| [Retry on silence](results/cut-bounded.jsonl.gz) | 11 / 12 | 12 / 12 | 3 |
| [Retry on silence or a complete idle line](results/cut-final.jsonl.gz) | 20 / 20 | 20 / 20 | 8 |
| [Repeat with the published runner](results/cut-repeat.jsonl.gz) | 20 / 20 | 20 / 20 | 5 |

- **The previous reader can still matter.** All four original misses occurred at 600 or 1,200 ms. The [v3 session code](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/xpb_protocol/xpb_protocol.cpp) ignores START during its wait for ACK. It has [three 500 ms windows](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/xpb_protocol/xpb_protocol.h). The reader allows one more START after 1.6 s without a configuration header, keeping the original three-second search deadline. A blocking serial read can finish after that deadline.
- **An idle line can arrive after CONFIG.** The intermediate reader received 14 bytes of configuration followed by the beginning of `A: 4.92V`. The final reader allows the same one retry if it recognizes a whole [v3 idle row](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/rtos_Tasks/serialTask.cpp) before the first measurement. It rejects malformed input and never searches for a new handshake after data begins.
- **Discard the partial recording.** In 30 of the final 40 mid-sample trials, 48–256 bytes preceded the next CONFIG despite clearing the input buffer. The accepted recording started with the negotiated configuration and contained exactly 21 complete readings with advancing timestamps newer than the interrupted run. The two final passes took 225–2,181 ms per reopen including all 21 readings, excluding the requested pause. These results describe host recovery with uninterrupted meter power. They establish neither uninterrupted measurement nor USB recovery after a power cut.

[Replay](test_interrupt.py) checks both cut locations, command order, byte offsets and sample times. It models the clock at the recorded resend position because the port logs contain elapsed time per attempt, not timestamps for individual reads. Separate [host tests](test_powerbread.py) exercise the timer threshold. Run `./Examples/Power/check.sh` offline. To repeat the physical experiment, close other monitors and use a verified, unloaded PowerBread v3 port on the USB host.

```sh
out=$(mktemp -d)
python3 -B Examples/Power/interrupt.py --port "$METER_PORT" > "$out/interrupt.jsonl"
```

## What passed on the host

[The tests](test_powerbread.py) use synthetic frames generated with the [v3.0.0 C++ encoder](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/xpb_protocol/xpb_protocol.cpp). The same three frames give 4.25 mJ on A and 5.40 mJ on B. The tests cover idle text, repeated values, the two shunts, damaged frames, missing data, timeouts and stopping on failure. The reader skips a preamble before CONFIG and recognizes idle text during startup. Once streaming begins, it stops on the first malformed frame. The protocol has no frame counter. Timestamp gaps can reveal some missing frames.

In a separate host experiment the upstream protocol state machine ran at the other end of a pseudo-terminal. Eleven synthetic frames over 100 ms at 3.3 V and 60 mA produced 19.8 mJ. A checksum error on frame four produced no partial capture. Both sessions ended with STOP and the simulated meter back in idle. This checks the exchange and arithmetic. The physical session above tests the USB exchange. Sensor freshness and absolute accuracy remain open.
