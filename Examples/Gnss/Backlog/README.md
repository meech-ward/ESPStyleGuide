# Can a larger UART buffer keep a fix fresh?

[GNSS receiver](../README.md) · [L76K hardware notes](../../../Hardware/Gnss.md) · [Delivery and deadlines](../../../Cpp/Delivery.md)

**Check the time since the UART owner last ran before feeding the parser.** A large ring may preserve every byte across a stall. The [GGA parser](../main/receiver.cpp) receives a timestamp for the end of a read. If that read drained five seconds of history, even a valid sentence can appear newer than it is.

## What the experiment does

The [firmware](main/main.cpp) compares a 2,048-byte ring with an 8,192-byte ring in a single boot. The Plus receives on UART1 at 9,600 baud, 8N1, GPIO44. TX stays unassigned. USB logs contain relative times, states, counts and a firmware digest. Coordinates, UTC and sentence contents stay off the console.

1. Accept three GGA reports within ten seconds. A valid no-fix report counts. This checks the input path independently of satellite reception.
2. Stop servicing UART1 for five seconds, with an extra scheduler tick to allow for tick phase. The UART driver continues to receive. On return read the state **before** consuming any input. The three-second freshness limit has expired.
3. Sample the driver's buffered byte count. Drain a snapshot of the event queue. Record `full` for software buffer full, `overflow` for hardware FIFO overflow and `other` for any other non-data event. These count observed events. The queue has 96 slots, and the counts cannot establish the number of lost bytes.
4. Call [`uart_flush_input`](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/api-reference/peripherals/uart.html) in both cases, including when the queue reported zero errors. Replace the parser to discard partial framing and the previous status. Require `waiting` and then an accepted report within six seconds. The latency starts after the flush. A new report establishes resumed input, with fix quality reported separately.
5. Release the driver before opening the next ring. On a failed read, missing report or failed cleanup the run cannot pass. The main task ends after both trials.

At 8N1 each byte costs ten bits, so five seconds at line rate could carry 4,800 bytes. The actual L76K output varies. `buffered` samples the driver once, before the flush. Its value can differ from the number actually discarded. Compare the extra 6,144 bytes of requested ring space with the cost of dropping queued work. A recorder needing every report needs an owner that keeps draining data and a way to carry original receipt times across the handoff.

## Run the checks

From this folder, `./check.sh` runs a [C++26 host test](test.cpp) against the real parser and synthetic [replay tests](test_replay.py). Use `SANITIZE=1 ./check.sh` for address and undefined behavior checks. A synthetic no-fix sentence arrived at 1 s in the model. At 5 s its on-time observation has expired. Feeding the same sentence for the first time at 5 s makes it appear current. The test also splits a sentence at every boundary around the parser reset.

For the board, follow the [Plus assembly notes](../README.md#set-up-the-board). Activate the [workspace SDK](../../../README.md#run-the-checks) and set `USB_HOST` and `BOARD_ID` from your private [bench inventory](../../Bench/README.md). Use the 16 MB S3 Plus profile. Flashing replaces its ESP application. The following commands run from this folder.

```sh
./build.sh
build=.build/plus/esp32s3
elf=$(shasum -a 256 "$build/gnss_backlog.elf" | cut -d' ' -f1)
private=$(mktemp -d)
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$BOARD_ID" --profile plus flash "$build"
python3 -B ../../Bench/bench.py --host "$USB_HOST" --id "$BOARD_ID" --profile plus \
    console --reset --seconds 50 --until '^BACKLOG (end|failed)' > "$private/console"
awk '/^BACKLOG begin / {seen=1} seen {print}' "$private/console" > "$private/status.txt"
python3 -B replay.py "$private/status.txt" --elf "$elf"
```

Check that the private console contains one fresh boot. Preserve the entire application response. The [checker](replay.py) requires both rings, complete rows, the expected image, a timed-out state before flushing and a first accepted report after restarting. It permits different occupancy and overflow counts because the input is live. Compare the rings on the same board across several boots. They ran consecutively and received different bytes.

## Three boots on the Plus

All six pauses lasted 5,009 ms. Each began with a fix and ended in `timeout`. On all six recoveries the parser moved through `waiting` before accepting a new fix. The UART hardware remained powered and receiving throughout each pause. See [boot 1](results/plus-1.txt), [boot 2](results/plus-2.txt) and [boot 3](results/plus-3.txt).

| Ring size | Bytes buffered at the snapshot | Full events per pause | FIFO overflows per pause | First report after flushing |
| --- | ---: | ---: | ---: | ---: |
| 2,048 B | 1,941–2,013 | 1 | 8–9 | 1,000 ms |
| 8,192 B | 3,155–3,211 | 0 | 0 | 980–1,010 ms |

Increasing capacity by 6,144 bytes removed the observed overflow signal. The owner still missed the reporting deadline. For a latest-value display, discard a backlog of unknown age, clear the partial sentence and wait for new evidence. For a logger, preserve acquisition timestamps at the source or mark uncertainty. A successful read alone gives neither the age of a queued sentence nor the number of lost bytes.
