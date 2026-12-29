# What if the last reply disappears?

Two XIAOs exchange eight numbered requests over raw point-to-point LoRa. In the failure case the listener accepts request 8 and deliberately withholds its acknowledgement. The sender still needs confirmation. The listener must stay awake, recognize the same request and answer it without delivering it twice.

Use this example to decide **when to release a reading**. A completed transmit lets the radio owner reuse a buffer. Only a matching acknowledgement lets the application advance. If all three attempts go unanswered, the result is unconfirmed. The receiver may have acted.

## Two radios on the bench

The 8 MB S3 kit and 4 MB C6 header Wio each took a turn as sender. [Both receive checks](results/check/) heard no matching packet during the requested 300 ms window. The C6 returned in 303 ms and the S3 in 306 ms. We ran five experiments in each direction on 20–21 December 2026 UTC. Each link includes the two devices’ own status rows.

| Experiment | S3 sends | C6 sends | Outcome in each direction |
| --- | --- | --- | --- |
| Ordinary delivery | [Logs](results/s3-normal/) | [Logs](results/c6-normal/) | Eight requests, eight deliveries and eight confirmations on the first attempt. |
| Suppress the final reply | [Logs](results/s3-drop/) | [Logs](results/c6-drop/) | The first attempt on 8 took 390 ms to time out. Nine requests produced eight deliveries. The repeat got a reply. |
| Different run IDs | [Logs](results/s3-mismatch/) | [Logs](results/c6-mismatch/) | The listener counted three ignored requests and sent no replies. The sender stopped on 1. |
| Reset the listener | [Logs](results/s3-interrupt/) | [Logs](results/c6-interrupt/) | Five confirmations. Three misses on 6. The sender reported 6 unconfirmed and never advanced to 7. |
| Start a fresh run | [Logs](results/s3-recovery/) | [Logs](results/c6-recovery/) | After both ESPs restarted, eight requests succeeded with fresh run IDs. No old work was resumed. |

**The reset request and the reset happened at different times.** The listener log ends at delivery 2, when the USB reader closed to request a reset. The sender still recorded replies 3 through 5 before the interruption took effect. The reboot folder contains the returning listener’s boot header and receive test. We cannot tell whether request 6 took effect. A product that must answer that question needs a record that survives reboot. [The same two Wios with persistent delivery](../Delivery/README.md#follow-reading-4) make that decision observable.

Across these ten runs the [archive check](test_results.py) counted 58 confirmed attempts. Median round trip was 121 ms (111–126 ms), including scheduling, polling and the intentional reply delay. The 14 missed attempts took 389–396 ms each. The radio reported RSSI of −59 dBm on the S3 and −59 to −58 dBm on the C6. These are short bench measurements. They do not establish range, battery life, or typical field loss.

| Host | Application bytes | Linked DIRAM bytes | Minimum free main task stack in completed trials |
| --- | ---: | ---: | ---: |
| S3 | 190,192 | 53,975 | 3,188 B |
| C6 | 172,304 | 52,174 | 3,664 B |

App sizes are the actual [hashed binaries](images.sha256). For linked DIRAM, run `python3 -m esp_idf_size --format json2` on each `wio_pair.map` and read the DIRAM used field. This includes linked code and data in that region. It excludes runtime allocations. Stack figures are the minimum of logged final high-water marks for a 4,096-byte task. The interrupted listener’s first boot has no final row.

[The pilot](results/pilot/) is separate. Its USB runner imported a different example’s replay module. The initial shell wrapper continued after checking the S3 alone. The pilot exchange passed the correct checker offline. We fixed the module lookup, added [a runner test](test_run.py) and completed both receiver checks before the ten runs above.

## Follow one request

- [The wire format](main/protocol.hpp) is twelve bytes. Two ASCII bytes `WL`, version 1 and kind (1 request, 2 acknowledgement) precede two big-endian 32-bit numbers. A public nonzero run ID selects this session. Sequence numbers start at one. The radio adds a CRC. These fields provide no authentication. Keep this lab off actuators and private data.
- [The receiver](main/protocol.hpp) accepts exactly the next number. It answers a repeat of its most recent delivery. A different run, wrong kind, older number or skipped number cannot advance the count. A single outstanding request makes one number enough. This state lasts one boot. See [durable delivery](../../HaLow/Delivery/README.md) if reboots must preserve effects.
- [The application](main/main.cpp) gives each request three attempts. It waits 350 ms after TX completion for an acknowledgement. The listener delays its reply by 50 ms to let the sender switch into receive mode. A completed listener stays available for up to 1.5 s within its 12 s session. The extra time matters even when the application has finished its work.
- [The radio adapter](main/radio.cpp) returns a packet, an ordinary empty receive window or a terminal failure. A CRC failure or unrelated payload cannot count as a delivery. The owner polls DIO1, checks the IRQ mask and uses a separate host deadline for a missing interrupt. Each radio TX has a 150 ms timeout.
- [The SPI adapter](main/bus.cpp) implements the [Semtech C hooks](https://github.com/Lora-net/sx126x_driver/tree/v2.5.0) on a single task. It checks BUSY, sends command and data in one SPI transaction and reads past the driver's dummy bytes. After a completion failure the descriptor and both buffers stay alive. The bus rejects further operations until reset. This application never enters radio sleep.

## Hardware and limits

Use the [two wired probe profiles](../README.md#choose-the-two-boards) first. This example targets the 8 MB S3 kit on the board-to-board connector and the 4 MB C6 header carrier. DIO1 is GPIO39 on S3 and GPIO1 on C6. The example uses the [Wio TCXO and RF switch](https://files.seeedstudio.com/products/SenseCAP/Wio_SX1262/Wio-SX1262_Module_Datasheet.pdf) with DIO3 at 1.8 V and automatic DIO2 control, as in the [S3 kit configuration](https://github.com/meshtastic/firmware/blob/master/variants/esp32s3/seeed_xiao_s3/variant.h). It starts neither Bluetooth nor Wi-Fi.

**US bench only.** Check the actual modules, local operating conditions and supplied antennas before power. Fit the correct LoRa antenna to each Wio. [Seeed’s equipment grant, page 2](https://files.seeedstudio.com/Seeed_Certificate/documents_certificate/113010003-FCC.pdf#page=2) lists the digital transmission range and installation conditions, including at least 20 cm from people and no antenna co-location. Separate the two boards. This lab uses 907.8 MHz, 500 kHz bandwidth, spreading factor 8, coding rate 4/5, a twelve-symbol preamble, explicit header, private sync word and a requested power of −9 dBm. A software setting is not a measurement of radiated power or compliance.

This replaces the ESP firmware on both hosts, including any existing Meshtastic installation. It exercises the underlying LoRa radios. It does not join a mesh, use LoRaWAN, need a gateway or forward any GNSS data.

## Reproduce

From the workspace root, check the protocol and archived evidence offline. The build fetches [Semtech v2.5.0](https://github.com/Lora-net/sx126x_driver/tree/a10c5dfdf89788c6ac805e9fe98889de44175aa2) into the ignored build directory and verifies the revision. ESP-IDF 6.1.1, its matched GCC 15.2.0 toolchains, GNU C++26, GNU C23 and size optimization are used with exceptions and RTTI disabled.

```sh
./Examples/LoRa/Pair/check.sh
SANITIZE=1 ./Examples/LoRa/Pair/check.sh
# Activate your ESP-IDF environment first.
./check.sh latest
cd Examples/LoRa/Pair
./build.sh s3-b2b
./build.sh c6-header
shasum -a 256 -c images.sha256
./Sim/check.sh
SANITIZE=1 ./Sim/check.sh
```

The optional [SPI simulation](Sim/check.sh) uses the real driver and host GPIO/SPI substitutes. It exercises command offsets, a stuck BUSY line, mismatched completion, late access to buffers and the refusal to queue another transfer after a failure. It needs the pinned source fetched by either build.

Use the [bench inventory](../../Bench/README.md#know-which-board-will-change). Export `USB_HOST`, `WIO_S3_ID` and `WIO_C6_ID` for the verified boards. Keep all three private. From this directory, flash only the two LoRa profiles.

```sh
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_S3_ID" --profile sense flash .build/s3-b2b/esp32s3
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$WIO_C6_ID" --profile c6 flash .build/c6-header/esp32c6
out=$(mktemp -d)
python3 -B run.py check "$out/check"
```

The [runner](run.py) resets both hosts, expects one boot each, checks both ELF hashes against the local builds and issues just one command per boot. Boot alone leaves the radio in standby. The `CHECK` command opens one 300 ms receive window with no transmission. Each output directory must be new. Review the application rows before sharing. The runner combines each verified boot header with the rows from its command.

The following commands **transmit**. Run them only with both boards and antennas set up for this US test. Choose which end sends and reverse it to exercise both directions.

```sh
for sender in s3 c6; do
    for mode in normal drop mismatch interrupt recovery; do
        operation=$mode
        if [ "$mode" = recovery ]; then operation=normal; fi
        python3 -B run.py "$operation" "$out/$sender-$mode" --sender "$sender" --us-antennas || break 2
    done
done
```

The `interrupt` operation deliberately resets the listener after observing its second delivery. The exact number of acknowledgements before reset varies with the USB host. For offline replay of an interruption, supply the reboot capture as well as the two original logs.

```sh
s3=$(shasum -a 256 .build/s3-b2b/esp32s3/wio_pair.elf | awk '{print $1}')
c6=$(shasum -a 256 .build/c6-header/esp32c6/wio_pair.elf | awk '{print $1}')
dir="$out/s3-interrupt"
python3 -B replay.py interrupt "$dir/esp32s3.txt" "$dir/esp32c6.txt" \
    --sender-elf "$s3" --listener-elf "$c6" --reboot "$dir/reboot/esp32c6.txt"
```

[Replay](replay.py) checks a particular experiment. An ordinary run expects eight requests and eight replies with no retries. A dropped final reply requires a ninth request and exactly one repeat. A mismatched run requires the listener to see and ignore all three attempts without replying. A quiet listener alone cannot prove that the wrong run ID was rejected. Extra losses fail this comparison even if the application eventually succeeds. Check both logs before changing timeouts.
