# Sleep, wake and power on a XIAO

[Hardware handbook](README.md) · [Timer firmware](../Examples/TimerWake/README.md) · [Radio sleep](../Examples/LoRa/Sleep/README.md) · [Meter analysis](../Examples/Power/README.md)

**Decide what needs to wake.** The ESP, an external sensor, a radio and a USB connection can each be in different states. A sleeping processor alone tells you little about board current.

## Pick the right experiment

| Question | Observe | What can still go wrong? |
| --- | --- | --- |
| Did my task resume? | Check the light-sleep return code, [wake cause bitmap](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/sleep_modes.html) and elapsed monotonic time. | A timer wake can be early relative to an application deadline. A pending event can prevent entry. |
| Did my device reboot from sleep? | Confirm both the deep-sleep reset reason and expected wake cause. Validate a bounded record before using it. | Startup takes time. Normal RAM state and task handles do not carry over. Reset and loss of power are different experiments. |
| Did USB come back? | Reopen by device identity and request the result from the device. Check the run ID and the complete sequence. | The OS may still list a serial port that no longer handles reset or data. |
| Did the accessory sleep? | Check the actual command, the wire handshake and a readback after wake. | A sensor can remain powered. A radio can lose its configuration. A carrier may leave wake pins disconnected. |
| Did we use less energy? | Measure voltage and current over the whole cycle, including the wait, restart, warm-up, retries and shutdown. | An average alone hides peaks. A USB probe can change the circuit being measured. |

## The two clocks

The [ESP timer](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/esp_timer.html#sleep-mode-considerations) gives a monotonic time within a boot. After light sleep check that time against the original deadline. If the job must wait at least that long, recheck before doing the work. Bound the number of retries and define what to do when the remaining interval is too short for sleep.

After deep sleep the application starts again. The [system clock](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/system_time.html) in our isolated trial uses RTC and high-resolution timers with no clock synchronization. We record a difference between the last pre-sleep sample and the first application sample on wake. It includes startup. A product with a clock that can jump needs an explicit policy for stale timestamps. A record in RTC memory is useful across a planned timer wake. Use [persistent storage](../Examples/LoRa/Delivery/README.md) for work that must survive an ordinary restart.

## How early is early?

On [the same timer firmware](../Examples/TimerWake/README.md#is-it-time-to-do-the-work), a first 100 ms request returned about 8.4 ms early on both S3s and 0.61 ms early on the C6. Moving sleep code to internal RAM reduced the first error on the 8 MB S3 to 0.296 ms at a cost of 5,899 bytes of linked DIRAM. The [C++ deadline example](../Examples/TimerWake/Deadline/README.md) uses the original due time and gives up after two attempts. On [six boots](../Examples/TimerWake/Deadline/README.md#what-changed-when-the-retry-ran-on-hardware), retries aimed right at the deadline woke early again. Ones aimed halfway into the permitted 2 ms window succeeded. Choose what a missed slot means for your own application.

When a radio is listening, keep its receive path active and use an independent timer to bound the wait. The [two Wio carriers](../Examples/LoRa/IrqWake/README.md) both woke their hosts from light sleep through DIO1. With the interrupt route deliberately disabled, both timers woke the hosts and both radios still reported the event.

## When a port disappears

Espressif documents USB Serial/JTAG behavior on [S3](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/usb-serial-jtag-console.html#sleep-mode-considerations) and [C6](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-guides/usb-serial-jtag-console.html#sleep-mode-considerations). Deep sleep disconnects native USB. Light sleep can leave the host with an unresponsive port. A USB reset during diagnosis destroys the evidence for some tests.

1. For a finite trial, let the whole schedule finish. Close the old handle. Match the same board in the inventory, reopen and request a complete report. A separate serial adapter can help when native USB is itself under test.
2. Check data transfer separately from the DTR and RTS control signals that reset the chip. Our Plus answered a status request while a control request failed. Keep incomplete captures distinct from a firmware timeout.
3. If the device is still listed and the result matters, a targeted USB device reset may preserve it. This recovered [a C6 report](../Examples/LoRa/IrqWake/results/c6-header-one.txt) without removing power. Match the live USB address to the selected board immediately before resetting. The identical vendor and product IDs are shared across these boards. Avoid resetting the hub.
4. When control remains unavailable, disconnect and reconnect the specific board, verify its identity, then retry the [first-contact procedure](Xiao.md#first-contact-and-recovery). For a new sleep application, boot into a command prompt or provide a deliberate escape before entering a loop.

## XIAO PowerBread

**Candidate for comparing long, repeated workloads.** The [PowerBread](https://www.seeedstudio.com/XIAO-PowerBread-p-6318.html) needs its own XIAO to run the meter. The controller is separate from the board being measured. For the three-port bench use a spare XIAO ESP32-C6 as the meter controller in place of the GNSS assembly. Keep the two Wio boards together. The [v3 firmware](https://github.com/nicho810/XIAO-PowerBread/releases/tag/v3.0.0) also supports XIAO ESP32-S3 and C3. [The meter on the bench](../Examples/Power/README.md#first-meter-session) streamed data on the former display C6. The radio load remains unmeasured.

**The small slide switch beside the LCD controls the outputs.** We saw working USB data and both rails at 0 V until it was switched on. Then A carried the 5 V rail and B carried 3.3 V. The [illustration](https://github.com/nicho810/XIAO-PowerBread/blob/main/Docs/Images/pic_hardwareSpec.webp) shows different example values. Check the actual bus voltages. The [v1.2 schematic](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/PCB/v1.2/Schematic_v1.2.pdf) places the output switch upstream of both rails. Leave the dial released during startup. Holding it down enters [configuration](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/src/main.cpp#L149-L182).

1. With power off, identify the board revision, controller orientation, connectors and shunt markings for both channels. A marking of `R020` means 20 mΩ and `R050` means 50 mΩ. Check the actual hardware. The [earlier configuration guide](https://github.com/nicho810/XIAO-PowerBread/blob/main/Docs/sysConfig.md) lists 20 mΩ while [v3 defaults](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/sysConfig/sysConfig_user.h) specify 50 mΩ. Using 50 mΩ for a 20 mΩ shunt reports just 40% of the current. Restart the meter after a change. The [serial task](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/rtos_Tasks/serialTask.cpp#L84-L98) caches these settings at startup.
2. Start with the meter alone and no load. [Inspect both channels](../Examples/Power/README.md#powerbread-v3) for configured resistance, bus voltage, signed offset and reporting intervals. Verify channel mapping and scale with a known steady load before interpreting any radio trace. Save an unloaded trace too.
3. Choose a single measured supply path for the target. Its ordinary USB power can bypass the meter. The [sleeping listener](../Examples/LoRa/PacketWake/README.md) currently needs USB commands and readback. Arrange independent triggering and logging or a verified data connection with the supply isolated before measuring that board. Keep the peer separately powered.
4. Start with long active and idle periods. Then alternate matching trials with the S3 awake or sleeping between requests, keeping its radio in receive mode and GPIO38 active. Use the same observation count and a fixed interval. Count unique requests with a reply at the C6. Compare repeated whole windows including all waits and retries. Report energy per confirmation and variation between runs.

### What the meter can resolve

The [INA3221](https://www.ti.com/lit/ds/symlink/ina3221.pdf#page=28) reports shunt voltage in 40 µV steps. That works out to 0.8 mA per raw step with 50 mΩ or 2 mA with 20 mΩ. These are scale calculations. Offset, calibration, load variation and sampling still matter. A displayed zero cannot establish microamp sleep current.

The [serial task](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/rtos_Tasks/serialTask.cpp#L43-L56) timestamps the latest published values at transmission. The [sensor task](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/rtos_Tasks/sensorUpdateTask.cpp#L51-L72) can retain an earlier value and the [driver](https://github.com/nicho810/XIAO-PowerBread/blob/v3.0.0/Firmware/XPB-Firmware-PlatformIO/lib/INA3221Sensor/INA3221Sensor.cpp#L49-L54) requests averaging. Two 10 ms frames can report the same observation. Keep repeated values when integrating. A clean 100 Hz stream can still miss a brief transmit peak. Vary the start offset across repeated trials and avoid drawing conclusions about peak current or brownouts from this trace alone.

## First meter run

Choose the boundary before connecting a meter. Document whether the measurement includes the carrier, regulator, LEDs and sensors. Identify the meter and supply first. Follow the meter and board manuals for input limits, insertion point and any separate USB supply. Avoid a second power path through the debugger. Verify the board reaches a known active workload with the meter present.

- Start with a repeatable input and a separately powered receiver. Compare one delivered observation per wake with a batch of the same observations. Keep firmware, antenna, distance and observation count fixed where possible.
- Record instrument range, sampling rate, gaps, voltage at the load and sampled peaks. Align the trace with boot, peripheral setup, acquisition, send, receipt, retry and idle. Check for a supply dip on startup before changing timeouts.
- Count unique committed effects using an independent receiver log. A radio send or duplicate acknowledgement can inflate a delivery count. Include failed attempts in the energy total. [Integrate an export](../Examples/Power/README.md) and compare energy per confirmed effect.
- Repeat trials and report the spread. The current calculator fixture is synthetic. The radio trials establish timing and behavior only. No radio current, battery life or range was measured.
