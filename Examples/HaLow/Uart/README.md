# Did the other S3 get the message?

Two LILYGO T-Halow VER1 boards can exchange small binary messages over HaLow with only USB power and data cables. In this example each ESP32-S3 runs the same C++ firmware. The USB host checks the radios, starts the two roles and collects results. The S3s exchange every request and response through their TX-AH radios. Leave the Ethernet sockets empty. [Wired IP traffic](../Bridge/README.md) is a separate test.

**Start with the [measurements and failures](results/README.md).** The pair completed 10 of 11 batches on 15 December. The [next three ordinary runs](results/README.md#three-ordinary-failures-on-20-december) all failed on the same image. In one, the AP verified a reply while the station failed waiting for its modem to acknowledge sending that reply. Keep a separate result for each end of an exchange.

[Six later trials with Ethernet cables attached](../Bridge/Alongside/README.md) also stopped early. Two ran during measured video traffic and four ran without it. Use the [Ethernet bridge](../Bridge/README.md) for the host network experiments. The UART results do not establish reliable command delivery.

The [diagnostic build](Cause/README.md) separates a rejected header from a new frame arriving during a pending local acknowledgement. A longer turnaround still left all six slower batches incomplete.

## Read the caller first

- [`ping` and `echo`](main/exchange.cpp) each have one UART owner. For every request, the sender checks both stages of local acceptance. It then needs a matching response from the intended peer before moving on. A complete response must decode within one second of the start of the attempt. Each local stage also has a one-second response timeout. A stalled local transaction can outlast the peer deadline. Scheduling and blocking driver calls preclude a hard real-time bound.
- [The frame](main/packet.hpp) carries two addresses, a type, request or reply marker, fresh run number, sequence and test bytes. Compare every byte. On this firmware the outgoing type `00` becomes `HI` on reception. Lengths of 24, 48, 64, 96 and 128 bytes include the 14-byte header. The run number separates trials. It provides no authentication.
- [The decoder](main/decoder.hpp) gets one byte at a time. Lines end in LF or CRLF. After `+RXDATA:N` it consumes exactly N bytes, including embedded zeros, line breaks, fake replies and fake headers. The caller uses each borrowed view before the next `push`. Incomplete input is ordinary. A bad length poisons the decoder until a new session. Never look for a plausible text boundary inside a binary payload.
- [The USB entry point](main/main.cpp) accepts `HELLO`, then one role or a private raw `RELAY` session. The relay is for trusted setup and diagnostics. It exposes the module's command interface, including persistent settings. Keep it off shared networks and avoid raw console logs.

### What the caller knows

| Last observation | What it establishes | Next action |
| --- | --- | --- |
| `OK` after the transmit command | The modem expects exactly N bytes. | Write the frame once. |
| `OK` after those bytes | The modem accepted a local write. | Wait for a matching reply under the original deadline. |
| Different run, sequence or content | The outstanding request remains unresolved. | Ignore the frame. Keep the same deadline. |
| Clean timeout after both local acknowledgements | The peer may already have acted. | Retry once with the same identity if repeating is safe. |
| [Unfinished input at expiry](results/README.md#cut-the-ap-with-a-request-outstanding) or a [local error](results/paced-final.txt) | The transaction failed. The peer's state may be unknown. | End the session and re-establish the command boundary. |
| Matching reply | The echo peer observed the complete request. | Advance the sequence. |

For another device, keep the difference between *needs more bytes*, *complete* and *failed* in [`Decoder::push`](main/decoder.hpp). `std::expected<std::optional<Event>, Error>` lets the reader handle failure first, skip incomplete input and then inspect the event. The event borrows a view into the decoder's buffer. If another task needs the contents, copy the required fields into an owned value before reading again.

### Where a retry is safe

A sender can repeat its current request once after a clean timeout, keeping the same run and sequence. The receiver remembers enough to regenerate the previous reply. A duplicate never advances the expected sequence. With one outstanding request, remembering one previous result suffices. Both roles wait 40 ms between ordinary turns. The sender pauses another 170 ms after a timeout before trying again. These are bench settings, with delays rounded to ticks.

The receiver stays alive for two seconds after seeing the last new request. A repeat does not extend that window. Reusing this pattern for a command with side effects requires recording the result at the same time as the effect. See [durable delivery](../Delivery/README.md) for a persistent counter. The echo example has no durable state.

A missing reply after a completed local transaction is different from a missing modem prompt. If the modem could still be expecting binary bytes, stop. A blind retry might become part of the previous frame. A UART overflow, malformed header, partial frame at timeout, unexpected frame during a write or negative local acknowledgement also ends the session. Log the stage without dumping the data. Confirm the modem is back in command mode before resuming.

## Repeat offline

From the workspace root, each command below runs the [decoder tests](test_decoder.cpp), [frame tests](test_packet.cpp), [firmware simulation](simulation/exchange_test.cpp), checksums and [evidence tests](test_runs.py). The second adds address and undefined-behavior sanitizers to the C++ tests.

```sh
./Examples/HaLow/Uart/check.sh
SANITIZE=1 ./Examples/HaLow/Uart/check.sh
```

The simulation compiles [the real exchange code](main/exchange.cpp) against a scripted UART and virtual clock. It checks every outbound write, a truncated receive, the second acknowledgement, the retry budget, a same-size stale reply, and repeats at both ends of the sequence. It cannot model ISR delays or radio behavior.

## Prepare a dedicated pair

Read [the hardware notes](../Lilygo.md) first. The tests below use the US bench with both supplied antennas fitted, two USB data cables and the TX-AH firmware that reported `v1.6.4.3-28977, app:0`. They require the observed three-channel list, 2 MHz bandwidth, WPA-PSK and 6 dBm readback. They do not select a regulatory domain. Use only a verified local setup. No Ethernet cables, external network, battery, SD card or camera are needed.

Build on the SDK host. Select the two private USB digests from the [bench inventory](../../Bench/README.md#know-which-board-will-change). Assign the AP and station explicitly. The following writes each **ESP32-S3**. The radio has its own firmware and storage.

```sh
# Activate your ESP-IDF environment first.
./check.sh latest
Examples/HaLow/Uart/build.sh
python3 -B Examples/Bench/bench.py --host "$USB_HOST" list
for tag in "$AP_ID" "$STA_ID"; do
    python3 -B Examples/Bench/bench.py --host "$USB_HOST" --profile thalow \
        --id "$tag" flash Examples/HaLow/Uart/.build
done
```

Use the same full `FLASH verified elf` from both writes as `ELF`. Place [trial.py](trial.py), [configure.py](configure.py), [sweep.py](sweep.py) and [cut.py](cut.py) together on the USB host. Close other monitors. Run the remaining hardware commands there with the two USB digests and the verified ELF value.

If the dedicated pair already has matching settings, skip configuration. [Configuration](configure.py) is an explicit write to both radios. `new` expects two unconfigured stations with blank SSIDs. It generates a private network name and a random 256-bit pre-shared key, sets both radios before starting the AP and never prints the credentials. The radios can save them across power loss. A failure can leave only one radio configured. Diagnose the failed step before writing again. `resume` reselects AP on the designated board if both have the same saved lab network. Use only the applicable command.

```sh
runner="$HOME/esp-bench/.venv/bin/python"
"$runner" -B configure.py "$AP_ID" "$STA_ID" "$ELF" --write-us-bench new
# On a later boot if both returned to station mode
"$runner" -B configure.py "$AP_ID" "$STA_ID" "$ELF" --write-us-bench resume
```

The `fixed` and `auto` actions select MCS 0 and automatic rate selection (255). These also write both radios. The initial setup used the equivalent individual AT commands. The combined `new` path has a [simulated check](test_runs.py). The actual pair exercised `auto` and [`resume`](results/2026-12-20/resume.txt).

## Run and verify

The [USB runner](trial.py) sends one `HELLO` per S3 and gives the pair two seconds to return complete prompts. A missing or partial reply leaves the image unverified. A complete reply with a different ELF digest or serial profile is a separate failure. Both stop the test. The [bridge recovery experiment](../Bridge/results/physical/README.md#what-failed-in-the-controller) exercised this distinction on the same hardware.

```sh
runner="$HOME/esp-bench/.venv/bin/python"
"$runner" -Bu trial.py "$AP_ID" "$STA_ID" "$ELF" > normal.txt
"$runner" -Bu trial.py "$AP_ID" "$STA_ID" "$ELF" --ping ap --faults > faults.txt
"$runner" -Bu sweep.py "$AP_ID" "$STA_ID" "$ELF" > sweep.txt
```

`--faults` withholds replies 7 and 20 and sends the old reply for 6 just before 11. The stale reply has the expected length. `--interrupt` deliberately changes the AP to a station, observes two disconnected states separated by a two-second hold, then restores the AP and checks association before starting the application. This writes radio settings. It exercises rejoining before a new run. It does not interrupt an in-flight command. The [runner](trial.py) resets both S3s back to their USB prompts afterward. The separate radios can stay associated.

To interrupt a request in flight, run the following on the USB host. This also writes the AP role twice. The station runs the real sender. The AP stays in relay mode so the host can verify the exact first request, withhold its reply and take the AP offline before the first deadline. The runner records the failure, checks both radios are disconnected, restores the AP in a `finally` block and verifies rejoining. A process kill or power failure can still require `resume`. Run the ordinary trial again with a fresh identifier to check application recovery.

```sh
"$runner" -Bu cut.py "$AP_ID" "$STA_ID" "$ELF" --interrupt > cut.txt
"$runner" -Bu trial.py "$AP_ID" "$STA_ID" "$ELF" > after-cut.txt
```

Copy captures to the build host. From `Examples/HaLow/Uart` run the [checker](replay.py) as follows. For a different build, supply `--image file.json` with the actual verified `elf` field in the [recorded format](results/image.json). For `wire`, match `--ping`, `--interrupt`, `--faults` and the rate to the trial. The `cut` replay checks the observed stop with error 264 before a retry. A different outcome needs investigation even if the recorder finished. A complete sweep can report missing deliveries. Its final line only confirms cleanup.

```sh
python3 -B replay.py wire normal.txt --mcs 255
python3 -B replay.py wire faults.txt --mcs 255 --ping ap --faults
python3 -B replay.py sweep sweep.txt --mcs 255
python3 -B replay.py cut cut.txt --mcs 255
python3 -B replay.py wire after-cut.txt --mcs 255
```

The `wire` check requires both sides to finish successfully. Use these separate checks to reproduce the [20 December observations](results/README.md#three-ordinary-failures-on-20-december) offline. A passing `resume` replay verifies the recorded profiles and association. A passing `station-stop` replay verifies **a failed batch**, including the last accepted request, the station's error and both USB prompts after cleanup. It rejects an added `pair idle` marker. A different failure needs its own diagnosis.

```sh
logs=results/2026-12-20
python3 -B replay.py resume "$logs/resume.txt" --mcs 255
python3 -B replay.py station-stop "$logs/station.txt" --mcs 255
python3 -B replay.py station-stop "$logs/repeat.txt" --mcs 255
python3 -B replay.py station-stop "$logs/reverse.txt" --mcs 255 --ping ap
```

The [sweep](sweep.py) uses the raw relay on both boards. A Linux process sends fresh random data in both directions and looks for the exact returned header and bytes on the other serial port within 500 ms of local acceptance. No echo or application retry is involved. It checks for the expected bytes amid possible diagnostics. Use the C++ trial for strict framing and a verified round trip.
