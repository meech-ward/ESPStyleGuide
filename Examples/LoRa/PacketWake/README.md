# Can a sleeping receiver deliver every packet and still have a problem?

[Wio carrier](../../../Hardware/LoRa.md) · [Awake pair](../Pair/README.md) · [Check the interrupt first](../IrqWake/README.md) · [Radio sleep](../Sleep/README.md)

**Yes. Check the pin that controls the receive path.** The C6 received all eight replies in each ordinary trial. The S3 reported a much weaker signal when it let the SDK select the sleep configuration for GPIO38. We caught this by comparing the signal at the listening end.

## A successful packet count hid 33 dB

The Seeed [kit schematic](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Schematic_Diagram_Wio-SX1262_for_XIAO.pdf) shows RF_SW1. The [SPI adapter](../Pair/main/bus.cpp) drives that line through GPIO38, high while receiving. This S3 also uses GPIO39 for the interrupt. Enabling wake on the interrupt does not say what happens to the adjacent switch output.

In the sleeping receiver we now call [`gpio_sleep_sel_dis(GPIO_NUM_38)`](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/peripherals/gpio.html) before listening. It keeps the active pin configuration during light sleep. The same binary accepts `AUTO LISTEN` for the control trial, which leaves the SDK setting untouched after reset. Both trials drive the receive line high before entering sleep. The radio stays awake in both.

| S3 receiver | Completed three-boot series | S3 packet RSSI, dBm | C6 acknowledgement time, ms |
| --- | --- | ---: | ---: |
| Original awake Pair | [1](results/awake-1/) · [2](results/awake-2/) · [3](results/awake-3/) | −59 / **−59** / −59 | 111 / 121 / 121 |
| Light sleep, automatic pin configuration | [1](results/auto-1/) · [2](results/auto-2/) · [3](results/auto-3/) | −92 / **−92** / −91 | 107 / 111 / 114 |
| Light sleep, keep GPIO38 active | [1](results/normal-1/) · [2](results/normal-2/) · [3](results/normal-3/) | −59 / **−59** / −57 | 110 / 111 / 115 |

Values are minimum / median / maximum over 24 first-attempt deliveries in each row. All 72 got a reply. The C6 sender image was identical across the comparison. We ran awake controls and reversed the order of the two sleep settings in the middle pair of trials. No antenna or board movement was requested between trials. Two additional attempts, one automatic and one mismatched, lost the host SSH connection while starting the sender. We excluded both, restarted the boards and used new IDs. No packet-loss inference comes from those missing observations.

**What to take away.** Check every pin needed while the CPU sleeps, including switch enables and power rails. Compare the correct direction. The C6 reports the strength of replies, while this change affects the S3 receiving requests. This is a comparison of packet RSSI reported by the SX1262 at one bench position. It does not measure the pin voltage, calibrated path loss, usable range or energy. The awake comparison has different polling and USB output, so the timing difference cannot be attributed to sleep alone. This pin result applies to the kit. The header C6 routes the switch to GPIO23 and was the sender here.

### Two ways a wake can fail to deliver new work

- In [the dropped reply](results/drop-1/esp32s3.txt), wake 8 delivered request 8 and withheld its reply. Wake 9 arrived after 389,602 µs of sleep. The receiver recognized the repeat and replied without delivering again. [The sender](results/drop-1/esp32c6.txt) recorded a 390 ms miss and confirmed its second attempt.
- In [the wrong run](results/mismatch-1/esp32s3.txt), three packets woke the S3. It ignored all three. [The sender](results/mismatch-1/esp32c6.txt) stopped with the first request unconfirmed. The radio interrupt says work is waiting. The application still has to decide whether that work belongs to it.

## What happens to a packet?

1. The 4 MB C6 runs the [unchanged sender](../Pair/main/main.cpp). The 8 MB S3 arms a finite receive window on its Wio and enters light sleep. The radio keeps listening. Its DIO1 signal on GPIO39 wakes the ESP. A separate ESP timer is armed for 200 ms beyond the radio window.
2. [The S3 owner](main/main.cpp) checks sleep entry, the GPIO wake bit, the interrupt level, the SX1262 IRQ and the cleared line. A pre-existing high line or an ESP timer wake fails this specific experiment. See the [pending and timer cases](../IrqWake/README.md) for separate handling. It verifies frame length, coding, CRC mode and the [12-byte application format](../Pair/main/protocol.hpp) before deciding whether to deliver or reply. A run ID distinguishes trials. It offers no authentication.
3. The S3 keeps a fixed table of events until the host asks for `SHOW`. A 4.5 s initial radio window covers USB startup. Subsequent 1.2 s windows allow a request to repeat after a lost reply. After the last event the radio timeout itself wakes the ESP. No active poll for the receiving interrupt is needed. The separate reply path still uses the ordinary transmitter.
4. The [checker](verify.py) matches the run, switch setting and each wake to a delivery, repetition or ignored packet. Then it checks both boards against the original pair rules. One boot serves one trial. A second `SHOW` reads the same observations.

## Reproduce

From the workspace root, `./Examples/LoRa/PacketWake/check.sh` checks the traces and synthetic failure cases without a radio. With the [SDK active](../../../README.md#run-the-checks), build the original Pair images and this S3 application. The projects share a pinned Semtech driver under Pair. Each retains separate application builds.

```sh
cd Examples/LoRa/PacketWake
../Pair/build.sh c6-header
../Pair/build.sh s3-b2b
./build.sh s3-b2b
shasum -a 256 -c images.sha256
```

For the physical setup, follow the [US bench conditions](../Pair/README.md#hardware-and-limits) for these two Wios. Verify the operating country, antennas and separation before power. The [bench](../../Bench/README.md) uses private `USB_HOST`, `WIO_C6_ID` and `WIO_S3_ID`. The following replaces both ESP applications. The boards wait in standby on boot.

```sh
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_C6_ID" --profile c6 flash ../Pair/.build/c6-header/esp32c6
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_S3_ID" --profile sense flash .build/s3-b2b/esp32s3
```

The following commands **transmit**. Use only on the matching US setup with antennas attached. For an awake control, first use the [original Pair test](../Pair/README.md#reproduce) with `--sender c6` and both original images, then flash this listener. Keep placement fixed.

```sh
out=$(mktemp -d)
for trial in normal-1 auto-1 auto-2 normal-2 normal-3 auto-3 drop-1 mismatch-1; do
    python3 -B capture.py "${trial%-*}" "$out/$trial" --us-antennas || break
done
```

The [runner](capture.py) requires both image identities and the S3 command echo before sending. It can ask for a complete report again without retransmitting an application request. Failed reads stay separate. A host connection failure before a verified response leaves an incomplete experiment. Start a fresh trial with a new folder and ID.
