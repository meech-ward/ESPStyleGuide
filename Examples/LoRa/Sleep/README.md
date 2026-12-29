# How does a sleeping Wio wake up?

[Hardware setup](../../../Hardware/LoRa.md) · [Standalone SPI probe](../README.md) · [Host processor sleep](../../TimerWake/README.md)

This wired test puts the external SX1262 into sleep while the ESP stays awake. It issues no transmit or receive commands.

## The first command after sleep is special

A normal SPI command starts by waiting for BUSY to go low. In sleep, BUSY stays high. If every transfer waits first, the transfer that would wake the chip never starts.

1. [Verify standby and the selected packet type](main/main.cpp). Enter sleep with `SetSleep` (`0x84`), selecting warm (`0x04`) or cold (`0x00`).
2. Leave SPI alone during the transition. The [SX1262 data sheet, section 13.1.1](https://cdn.sparkfun.com/assets/6/b/5/1/4/SX1262_datasheet.pdf#page=67) describes a roughly 500 µs interval when commands are unavailable. Sample BUSY high after 1 ms and again after a task delay of at least 40 ms. `busy=11` records two samples.
3. Only the wake transaction skips the normal wait. Pulling NSS low initiates wake. We clock `GetStatus` (`c0 00`), as in [Semtech's board implementation](https://github.com/Lora-net/LoRaMac-node/blob/master/src/boards/NucleoL476/sx1262mbxcas-board.c#L148-L159), discard those reply bytes and wait up to 100 ms for BUSY to clear.
4. Explicitly request RC standby. Issue a fresh status command and read the packet type. Warm wake retained LoRa or GFSK. Cold wake returned GFSK in both cases. **Start with LoRa to demonstrate the difference.** Starting with GFSK alone cannot show that a cold wake cleared a setting. Reconfigure the modem after cold sleep.

The [four-case plan](main/cycle.hpp) runs three times per boot. A single owner holds the SPI device for that boot. A failed operation returns `std::unexpected(Failure{operation, error})` and stops the sequence. Even a timeout can leave a transfer outstanding, so the descriptor and its inline storage outlive the call. Never reuse them on that error path.

## What we measured

ESP-IDF 6.1.1, SPI2 at 1 MHz. Each row includes three complete boots, 18 warm and 18 cold wakes. Times are minimum / median / maximum in microseconds, measured by the ESP from starting the wake transaction through observing BUSY low. They include software, polling and scheduling. The final standby and readback checks happen afterward.

| Carrier | Warm µs | Cold µs | Smallest reported stack margin |
| --- | --- | --- | --- |
| S3 kit, [1](results/s3-b2b-1.txt) · [2](results/s3-b2b-2.txt) · [3](results/s3-b2b-3.txt) | 834 / 853 / 872 | 1,613 / 1,613 / 1,624 | 3,344 B |
| C6 header, [1](results/c6-header-1.txt) · [2](results/c6-header-2.txt) · [3](results/c6-header-3.txt) | 848 / 865.5 / 900 | 1,655 / 1,655 / 1,655 | 3,804 B |

All 72 complete cycles returned `0x22` on the fresh standby read and matched the expected packet type. The result establishes one setting's behavior. Recheck oscillator, frequency, interrupts and other settings needed by your application. We measured neither supply current nor time to a usable RF packet. [Wake the ESP from DIO1](../IrqWake/README.md) for a different experiment with the radio still listening.

[One incomplete capture](results/s3-truncated.txt) contained the final standby line but missed intervening observations. Replay rejects it. The table describes complete captures and cannot estimate the probability of a lost USB response.

## Repeat

Run `./Examples/LoRa/Sleep/check.sh` offline to validate checksums, evidence and failure cases. For hardware, [identify the carrier and fit the antenna](../../../Hardware/LoRa.md) before connecting power. Activate [ESP-IDF](../../../README.md#run-the-checks) and set `BOARD_ID` and `USB_HOST` from the private [bench inventory](../../Bench/README.md). Both builds are needed to verify [all image hashes](images.sha256).

```sh
cd Examples/LoRa/Sleep
./build.sh s3-b2b
./build.sh c6-header
shasum -a 256 -c images.sha256
```

Choose the matching set before flashing. The S3 kit uses `carrier=s3-b2b`, `profile=sense` and `chip=esp32s3`. The C6 header uses `carrier=c6-header`, `profile=c6` and `chip=esp32c6`.

```sh
set -eu
carrier=s3-b2b
profile=sense
chip=esp32s3
build=".build/$carrier/$chip"
bench() { python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$BOARD_ID" --profile "$profile" "$@"; }
bench flash "$build"
folder=$(mktemp -d)
bench console --reset --seconds 5 >"$folder/boot"
test "$(grep -c '^entry 0x' "$folder/boot")" = 1
awk '/^entry 0x/ {started=1;next} started {print}' "$folder/boot" >"$folder/report"
python3 -B replay.py "$folder/report" --carrier "$carrier" --elf "$(shasum -a 256 "$build/wio_sleep.elf" |cut -d' ' -f1)"
```

Every reset runs the sequence once and leaves the radio in LoRa RC standby on success. Keep raw boot output private.
