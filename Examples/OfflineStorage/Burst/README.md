# Should a batch share one HTTPS connection?

[Draining a full ring](../Backlog/README.md) took almost an hour with a fresh TLS connection for each PUT. How much of that time could a different connection policy save? This experiment isolates the upload. A XIAO ESP32-C6 sends 192 synthetic readings to the same Pi SQLite recorder. It does no flash queue work, sensing, display polling or BLE. The durable monitor still opens a fresh client for each reading.

## Measured on the C6

**Try bounded reuse when there is already a backlog.** On this isolated network it more than halved the time spent in requests in both runs. Fresh connections still make sense if work arrives slowly, the active session costs too much RAM or the server needs the slot. Opening fewer connections barely changed latency on the [one-second HTTP display](../../AirDisplay/README.md#compare-new-and-persistent-connections).

Each row covers 96 scheduled readings. For each reading, sum the time inside [`Block::send`](main/main.cpp) across attempts, including setup and cleanup in that call. The sums omit logging, scheduling between calls and the deliberate 500 ms retry delay. A percentile gives the cost per reading, including cold starts. The final column is median free internal 8-bit heap after a fresh PUT or while retaining a reusable client.

| Capture | Policy | Requests / TLS sessions | Median | p95 | Sum | Free bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Normal](results/normal/expected.json) | Fresh | 96 / 96 | 513.53 ms | 563.83 ms | 52.38 s | 313,528 |
| Normal | Up to 12 | 96 / 8 | 247.65 ms | 660.38 ms | 22.02 s | 285,640 |
| [Lost receipt](results/lost/expected.json) | Fresh | 96 / 96 | 514.40 ms | 593.58 ms | 50.76 s | 313,528 |
| Lost receipt | Up to 12 | 97 / 9 | 246.84 ms | 580.87 ms | 21.67 s | 285,640 |

The four 24-vs-24 comparisons in each run all favored reuse on total request time. In the normal run the first PUT of each reusable block took a median 661.07 ms and the subsequent PUTs 246.87 ms. **Budget for a cold request.** Even with a much lower median, reuse had the higher p95 in the first run. The 27,888-byte difference in free heap is an observation at those two stages of the client lifetime. The minimum across the entire second run was 276,184 free bytes. The uploader alone cannot establish whether this would fit alongside a display server and BLE on another build.

### Follow sequence 15

The [Pi log](results/lost/server.txt) shows a commit on session 13, its third request. The [C6](results/lost/monitor.txt) saw a transport error after 69.326 ms, discarded that connection and retried the same identity. The Pi recognized a repeat on session 14. The new attempt took 504.235 ms. Only then did the C6 advance to 16. The [closed database export](results/lost/readings.csv) contains all 192 identities exactly once. A client that advanced on local send would have no such confirmation. A client that minted a new key after timeout could store the same reading twice.

[Build identity and image sizes](results/images.txt) · [Normal sender](results/normal/monitor.txt) · [Normal receiver](results/normal/server.txt) · [Normal export](results/normal/readings.csv). The 4 MB C6 ran ESP-IDF 6.1.1. The round display's source was cleared. Results describe a synthetic queue ready to send, with one recorder and no subscription load. Use the [full-queue trial](../Backlog/README.md) for simultaneous sampling, flash and readers. Do not scale that trial’s duration directly by the ratio here.

## What owns the connection?

Read the [firmware](main/main.cpp) from `exercise`. One task owns a fixed route and one noncopyable `Block` per twelve readings. The HTTP client holds a pointer to its owner for synchronous connection events. The owner stays at the same address until cleanup. Each response still covers just **one reading**.

- Each cycle sends 12 fresh, 12 with reuse, 12 with reuse and 12 fresh. Repeat four times. Each block starts cold. The middle two also start separately. The [receiver](receiver.py) allows persistence only on eligible sequences and limits a connection to 12 replies.
- A retained client only changes its relative path. Check the pinned hostname and CA on connection establishment, the route before sending the body and the exact receipt after every PUT. Discard the handle on failure, a route change, incomplete data, a server close or a block boundary. The reading identity survives a failed attempt.
- The uploader retries one transport failure after a 500 ms delay. A refusal, wrong receipt or certificate error ends the run. For a long-lived worker use a [durable owner](../../RoomMonitor/main/durable.cpp) and specify a recovery action for each failure.
- Count connections twice. The C6 reports synchronous connect callbacks. The Pi numbers accepted TLS sessions and PUTs within them. A retained handle alone cannot establish reuse. The [replay](report.py) requires both counts to agree, the planned connection boundaries and every field in the database. Additional dropouts fail the prescribed trial even if the application eventually delivered every reading.

A warm socket can occupy memory and a server slot between requests. Here the next sample is already available. Do not carry a session across a change of endpoint or assume a server can afford idle clients. The Pi accepts one worker at a time. This test uses a private server identity and no client authentication. Keep it on an isolated test network with disposable data.

## Test without a board

Run `Examples/OfflineStorage/Burst/check.sh` from the repository root. Use `SANITIZE=1` to check the C++ path with address and undefined behavior sanitizers. The [host fixture](Host/check.cpp) calls the actual block and schedule with fake ESP-IDF calls. The [receiver tests](test_receiver.py) run real TLS on loopback with a disposable identity. The [collector tests](test_capture.py) simulate USB. None of their timings are board measurements.

## Run on one dedicated C6

Use the [Linux USB bench](../../Bench/README.md) and the [private Pi identity](../../RoomMonitor/Archive/README.md#bring-up-the-private-pi-receiver). Verify the physical C6 and preserve any prior [pending history](../Snapshot/README.md) before replacing the app. This image uses the [same outbox layout](../Comparison/partitions.csv) and leaves that partition unused. Keep the public CA on the build machine and the private key on the Pi. Stop other receivers on port 8443. Use a new database, output directory and log files for every run.

```sh
# Activate your ESP-IDF environment first.
lab=Examples/OfflineStorage/Burst
"$lab/build.sh" "$ca"
python3 -B Examples/Bench/bench.py --host "$USB_HOST" --id "$C6_ID" --profile c6 \
    flash "$lab/.build/esp32c6" --ca "$ca" --seconds 600
```

Set `elf` from the verified flash output. On the Pi, place [serve.py](../../RoomMonitor/Archive/serve.py) beside [receiver.py](receiver.py) if the checkout is unavailable. Use the Pi’s isolated IPv4 address in `pi`.

```sh
umask 077
python3 -Bu receiver.py --identity "$tls" --bind "$pi" --db readings.db > server.txt
```

On the Linux USB host keep [bench.py](../../Bench/bench.py), [run.py](../Endurance/run.py) and [capture.py](capture.py) together. Use its bench Python with pyserial. Pipe one Wi-Fi passphrase line to stdin. The collector resets the C6 and supplies the host's current time. Confirm the host clock first.

```sh
umask 077
python3 -Bu capture.py --id "$C6_ID" --elf "$elf" --receiver "$pi" --ssid "$ssid" --log monitor.txt
```

After `BURST PASS`, stop the receiver and use the closed database on the Pi or a consistent backup. Put the two logs and CSV together in `out` on the build host.

```sh
python3 -B "$lab/export.py" readings.db > "$out/readings.csv"
python3 -B "$lab/report.py" "$out" --elf "$elf" > "$out/expected.json"
python3 -B "$lab/report.py" "$out" --elf "$elf" --check "$out/expected.json"
```

Repeat with `--lose-at 15` added to the receiver and both report commands. The Pi closes the socket after the third commit of the first reusable block. The next PUT must repeat sequence 15 on a new connection. Check that there are still 192 distinct rows. Keep failed logs separate. A closed database alone cannot show a missing attempt.
