# Room monitor history

The [durable profile](../../OfflineStorage/Delivery/README.md) uses this same receiver and [request code](../main/request.hpp). Its client preserves the original boot across resets. Use the cross-boot checker there. The queue sizes, retry limit and single-boot reconciliation below apply to the ordinary build.

The [sampler](../main/main.cpp) hands a copy of each good conversion to the [archive worker](../main/archive.cpp) without waiting for Wi-Fi or storage. A [Python receiver](serve.py) commits it to a SQLite file and returns a receipt. This is a best-effort history for a single bench monitor. A gap can indicate a sensor outage, an unconfigured destination, overload or failed delivery. Check both endpoints to distinguish those cases.

## Run on a development machine

From this directory, use a C++26 compiler, Python 3.9 or newer with SQLite and OpenSSL 3. Set `OPENSSL` to the OpenSSL 3 executable if discovery fails. The checks use temporary files. Only the Python tests open sockets, on loopback with a dynamically selected port.

```sh
./check.sh
SANITIZE=1 ./check.sh
```

- The [worker check](check.cpp) runs the firmware code with scripted queue and HTTP calls. Twenty offers, including deliberate overflow and faults, produced 17 attempts, five matching receipts, nine failed deliveries and six drops. It checks cancellation during TLS, backoff and receipt, exhaustion of a retry, an incorrect ACK, certificate refusal, recovery and the largest accepted fields. The reported times and watermarks are stubs.
- The [receiver check](test_server.py) uses real HTTPS and an on-disk database. It reads the committed row after a lost reply, then verifies a retry and a server restart leave one row. It also verifies a new boot reusing a sequence, changed data under the old key, invalid measurements, a different CA, a busy database and recovery.
- The [accounting check](test_reconcile.py) compares a simulated application trace with controlled worker outcomes and SQLite contents. It exercises a commit without an acknowledgement, a missing row and a worker that prints before the sampler.
- The [durable replay](durable_sdk.py) checks the [recorded SDK trial](durable-sdk.txt) offline. Running the trial live is optional.
- The checks passed with and without address and undefined behaviour sanitizers on the C++ code. The [hardware results](../Trial/Bench.md) measure separate worker and sampler margins during TLS retries, full queues and web edits.

## Run ESP-IDF over loopback

The [SDK check](check_sdk.py) builds the [worker](../main/archive.cpp) for ESP-IDF's `linux` host target. It runs the real FreeRTOS queue and task, ESP HTTP client, ESP-TLS and mbedTLS against [the same receiver](serve.py). From the workspace root, run the following commands.

```sh
# Activate your ESP-IDF environment first.
python3 -B Examples/RoomMonitor/Archive/check_sdk.py
```

The [host adapter](loopback.cpp) supplies the loopback address, a stable connection generation and a monotonic clock for the log. The [ordinary probe](probe.cpp) creates the default event loop normally owned by station startup. The host build maps two lwIP includes to native sockets and embeds a temporary public CA. The only edit to the staged request header sets its port to one already reserved by the receiver on `127.0.0.1`. No listener on port 8443 is contacted. Treat timing, heap and stack values from this build as host diagnostics.

ESP-IDF 6.1.1 passed [all three runs](../results/sdk-https.txt). The macOS linker warned about duplicate SDK libraries and a duplicate `___assert_func` in the host build. The receiver observed `telemetry.test` in each TLS handshake. The check compares the worker's individual outcomes and counters with the connection count and exact SQLite rows.

| Receiver condition | Connections | Receipts | Failures | Retries | Stored rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| Same server name, different CA | 1 | 0 | 1 | 0 | 0 |
| Database locked across both attempts | 2 | 0 | 1 | 1 | 0 |
| Lock released, first reply lost after commit | 5 | 3 | 1 | 1 | 2 |

The last run repeated the first PUT after losing the reply. An explicit duplicate got the same receipt. Changing only its ppm returned a conflict. The final PUT used the largest accepted field values and received an ACK. Each run starts a fresh client process on the same receiver and database.

### Who restarts delivery if Wi-Fi stays up?

The upload task does. A receiver can start accepting writes again without a station event. Keep the oldest reading, wait about a minute after HTTP 500, then try that reading again. The separate storage task can still accept new readings during the wait.

Run the optional check from the workspace root. Allow time for the SDK build and one minute of real FreeRTOS waits. This target needs no board, lab network or credentials.

```sh
# Activate your ESP-IDF environment first.
python3 -B Examples/RoomMonitor/Archive/check_sdk.py --durable
```

The [durable probe](durable_probe.cpp) runs the unmodified [storage and upload tasks](../main/durable.cpp) and [flash queue](../../OfflineStorage/FlashRing/flash_ring.cpp). ESP-IDF's Linux partition emulator maps a temporary 4 MiB file from [the C6 partition layout](../../OfflineStorage/Comparison/partitions.csv). The C6 and Linux tables contain the same five entries. The Linux build omits the final checksum record. Four processes open that same file in order. The receiver keeps one disposable identity, loopback port and SQLite database. Each PUT opens a fresh TLS connection. The simulated station stays online with one unchanged route and connection generation.

1. Refuse the first valid PUT with HTTP 500 before committing. While the worker reports `refused`, offer a second reading. The queue must reach depth two. After the retry timer expires, the original reading must get its receipt before the next one can leave.
2. In a fresh process reuse sequence one under a different boot token. Commit this new sample and omit the reply. Exit while the worker is backing off, with one failed attempt and the head still pending.
3. Start the same image without submitting a reading. The first upload must name the previous boot. The receiver must confirm an identical repeat and leave its three rows intact.
4. Open the ring in a final process without starting the uploader. Verify there is no pending record and no TLS connection.

The [checker](durable_sdk.py) records the exact paths and bodies passed to the receiver’s decoder, including the refused request. It reads the committed identities and all four sample fields at each new TLS handshake, before that PUT arrives. It compares those snapshots with the expected insertion order, client counters, sender identities, receiver effects and final database. It also compares the worker’s reported retry interval with elapsed time between handshakes on the host. The worker must report 59–90 seconds. The first two handshakes must be at least 59 seconds apart, within three seconds of that reported wait.

In the [recorded run](durable-sdk.txt) on macOS with ESP-IDF 6.1.1 and a 100 Hz tick, the worker waited 60.079 s. The first two handshakes were 60.295 s apart. The worker drained both samples after one failure and one retry. Across the four processes, five TLS connections produced three distinct rows.

The transcript groups observations by source within each process. TLS offsets start at the first handshake of each process. The live check saves a fresh transcript in `.build/sdk-durable/build/durable-sdk.txt` under this directory. From this directory, run `python3 -B durable_sdk.py` for the same event and timing checks on the archived transcript without sockets or an SDK.

This run used the `linux` target on arm64 macOS 26.7.3 with Apple Clang 21.0.0, GNU C++26 and GNU C23, `-Og`, exceptions and RTTI off. The client used IDF’s mbedTLS 4.1.1. The receiver used Python 3.15.2, OpenSSL 4.1.1 and SQLite 3.54.1. Each build embeds a fresh CA and port, so its ELF digest identifies that run. Replay checks its format only.

Use the [C6 repair exercise](../../OfflineStorage/Repair/README.md) for device behavior. A process exit with a mapped file cannot establish survival through a flash power cut.

## Bring up the private Pi receiver

Keep the receiver on the isolated lab network. The monitor authenticates the server. The server accepts submissions from any client that can reach it. Use only bench readings and one monitor per database. Arrange a [security review](../../../Research/README.md#dedicated-security-review) before using this for private data, trusted client identities or remote access.

1. Copy [identity.py](identity.py) and [serve.py](serve.py) to the receiver. Check its clock. In their directory, set `PI_IP` to the test interface's individual IPv4 address. Create a private directory and identity once.

```sh
d="$HOME/room-bench"
mkdir -m 700 "$d"
python3 -B identity.py "$d/tls"
python3 -Bu serve.py --bind "$PI_IP" --identity "$d/tls" --db "$d/readings.db"
```

2. At `READY port=8443`, transfer only the public `$d/tls/ca.pem` to the build machine using a trusted connection. Keep `server.key` on the receiver. The issuer key is discarded when generating the identity. The server certificate is valid for 30 days. Reuse the same directory and database on restart. Before expiry, stop admitting readings and confirm the durable outbox is empty on the old build. On this bench, wait for a release to depth zero and reset into the bootloader before the next conversion. Check the stored history. Make a new identity in a separate directory and rebuild against its CA. If any records remain after expiry, preserve flash and the old database for an explicit migration. A new CA changes the destination tag. Neither changing the route nor setting the clock back is a migration.
3. With ESP-IDF active, run [the monitor build](../build.sh) from the repository root. Replace `CA_FILE` with the path to that public certificate.

```sh
./Examples/RoomMonitor/build.sh "$CA_FILE"
```

4. After flashing, send `CLOCK <unix-seconds>` at `TIME READY` from an accurate, trusted clock. At `WIFI READY`, use the [private bench join](../../Bench/README.md). Send `SOURCE <Pi IPv4>` over USB. The client connects to that address and checks the certificate against `telemetry.test` and the embedded CA. No DNS record is needed.
5. Compare the sender's `result=ack` rows with the receiver's `effect=stored` or `effect=repeat`. Restart the receiver with `--lose-first-ack` to exercise an ambiguous delivery. Expect `no_reply_after_commit`, then a repeat for the same boot and sequence. Inspect the database on the receiver.

```sh
sqlite3 -readonly "$d/readings.db" \
  'SELECT boot, sequence, time_ms, ppm, temp_mc, rh_milli, stored_utc
     FROM readings ORDER BY rowid DESC LIMIT 12'
```

### Reproduce a full queue

On the isolated bench, start the receiver with `--slow-start` in place of `--lose-first-ack`, then start a fresh monitor boot. It sleeps four seconds **after** committing each accepted request with sequence 1–12, including identical retries. The database is unlocked during the wait. This single-threaded receiver also delays accepting the next TLS connection. Above 12 it returns immediately. The delay applies again on a new boot. See [the measured comparison](../Trial/Bench.md#which-readings-survived) for this test and a receiver restart with a different certificate issuer. Use the ordinary command to remove it.

For a refusal before storage, use `--busy-start` alone. The receiver waits 2.2 seconds on each request through sequence 12. The first request for each boot and sequence gets HTTP 503 before SQLite. A second request follows the ordinary commit path. The refusal list lives in the server process. Keep it running for the whole trial. Use a fresh process per trial and keep the `ARCHIVE` rows alongside a backup of the database. See [the paired results and monitor builds](../Trial/Retry.md) before deciding when to skip a retry.

Watch `queued` on the dashboard and compare `archive=full` with `result=transport` on USB. At five outstanding jobs one can be in progress with four waiting. A full queue refuses the newest offer immediately. In the [measured run](../Trial/Bench.md#which-readings-survived), the first ten failed jobs were all stored. Wait until later uploads succeed and the queue drains before comparing counters.

### Refuse one valid request before storage

Start the test receiver with `--refuse-first` to return HTTP 500 on its first valid PUT. Invalid requests still get 400 and leave the trial armed. The receiver prints `ARCHIVE injected_http=500` before touching SQLite for that request. Keep this raw log alongside the USB capture. The [delivery export](../../OfflineStorage/Delivery/export.py) omits this marker because it has no reading identity.

Look for `result=refused` on the monitor. Keep the receiver running. An identical PUT can now commit and receive its ACK. The ordinary worker ends that job on HTTP 500. The [durable worker](../main/durable.cpp) retains the same head and retries after about a minute on a stable route. Look for `RETRY`, then `SEND` with `result=ack` and a matching `STORE released`. A route change can trigger an earlier attempt.

### Delay one receipt across a restart

Pass `--pause-at 3` to [serve.py](serve.py) for the [restart trial](../../OfflineStorage/Delivery/README.md). The receiver waits four seconds after the first new commit of sequence 3, after closing the transaction and before returning the receipt. A repeat bypasses that pause. Use a fresh receiver process for each run. Choose at most one fault mode per process.

## Account for one boot

Save one continuous [USB capture](../README.md#capture-a-complete-boot) from `ROOM boot=` through the last worker result. Use the monitor ELF digest from [the image check](../images.py) for the build actually deployed. Keep the raw capture private. Let the queue drain and collect `/api` between conversions. Leave the USB capture running until the last result is printed. Check against the same single-monitor database on the receiver or a consistent SQLite backup.

```sh
curl -fsS "http://$MONITOR_IP/api" > snapshot.json
python3 -B reconcile.py monitor.log snapshot.json readings.db --elf "$MONITOR_ELF"
```

[The comparison](reconcile.py) reads SQLite in read-only mode and compares the prefix ending at the snapshot's sequence. Its counter check requires a quiet interval. If a conversion races the snapshot, take another snapshot while still capturing that boot. Keep each reset in a separate capture. In the sample command, replace `monitor.log` with the file saved in `$capture`.

- `dropped` gives the admission reason. No worker result is expected for that reading.
- `confirmed` counts ACKs with matching stored data. A missing acknowledged row or a different body fails the check.
- `stored_without_ack` lists committed readings whose jobs ended without a usable receipt. `unconfirmed_absent` lists the remaining failed jobs absent at comparison time. A receiver can still finish a pending write later.
- `observed` reports the longest interval between conversions and the sequence ending it. It also gives the slowest worker job in microseconds, including retries and excluding time waiting in the queue. Stack and internal heap minima are the lowest values printed in the corresponding sample and worker rows, in bytes. Missing observations are `null`. The host fixture uses zero for unmeasured values.
- `fault_reports_before_last` counts logged sampling failures before the last conversion. A cleanup retry can report the same outage twice. No sequence is allocated during an outage. Use acquisition times to see gaps.

In the [controlled test](test_reconcile.py), conversions 1 and 3 were dropped, 2 was confirmed, 4 was stored without confirmation and 5 was absent. The [application trace](../results/app.txt) supplies the conversions and the actual firmware JSON encoder’s snapshot. Admission and delivery counters are scripted. The test adds matching worker results and database rows. No device delivery rate can be inferred from this fixture.

[Try a different connection policy](../../OfflineStorage/Burst/README.md) with 192 synthetic samples and a lost receipt. This exercises a separate C6 application and a bounded HTTP/1.1 receiver. The ordinary and durable monitors keep their existing connection policy.

## Receipt and retry rules

The app shares [clock provisioning and the certificate name](../../HttpsSample/main/transfer.hpp) with the smaller HTTPS exercise. Its own request includes the full conversion, carries a boot token across a retry and rechecks the destination between opening TLS and sending the body. Use the receiver in this directory for this wire format.

Each PUT addresses `/samples/<boot>/<sequence>`. The boot token is 16 lowercase hex digits. Sequence starts at one and fits in 32 bits. The plain text body contains exactly four decimal integers with one space between fields and a final newline. For example, a sample at five seconds with 850 ppm CO₂, −1.234 °C and 65% relative humidity sends the following body.

```text
5000 850 -1234 65000
```

`time_ms` is the original monotonic conversion time in milliseconds since boot. `stored_utc` is the receiver's UTC time when the row was inserted, with one-second precision. The receiver checks the measurement ranges and stores a single row per boot and sequence. Only an identical repeat receives the same `ACK <boot> <sequence>` and newline. A conflict returns 409 without changing the prior row. The monitor requires status 200, a complete response with a matching explicit length and the exact receipt. It does not follow redirects.

The receiver asks for [SQLite synchronous=EXTRA](https://www.sqlite.org/pragma.html#pragma_synchronous) on each connection, including the one that creates the table. In the default DELETE journal mode this adds a directory sync after journal removal. The transaction must commit before the handler writes a receipt. A configuration or commit failure during a PUT gives 503. The [loopback tests](test_server.py) check the setting at the writes and the response on failure. Earlier captures used the SQLite defaults. Actual power loss, filesystem behavior and the Pi's storage hardware still need separate testing.

In the default build the worker waits 250 ms before **one retry** for a transport failure, an incomplete read or HTTP 503. Each attempt opens a fresh client. Its three-second I/O timeout applies per operation. The total attempt can take longer. A certificate rejection, other HTTP refusal, malformed ACK or retired destination ends delivery. Queued jobs keep their original address. The worker rechecks the station generation before attempting, before sending the body and after the response. A changed destination or observed disconnect invalidates old jobs even if the same address returns. A write already handed off can still commit at the old receiver.

| Counter | Meaning |
| --- | --- |
| `queued` | Up to four waiting plus one active. A nonblocking offer briefly reserves its count before queue insertion. |
| `dropped` | Worker unavailable, destination missing or changing, or queue full. The newest offer is discarded. |
| `sent` | Matching ACK received while the job still belonged to the current station generation. |
| `failed` | Accepted job ended without a current receipt. Storage may have succeeded. |
| `retries` | Additional attempts started, excluding a retry cancelled during backoff. |

Read the individual counters as a snapshot during activity. Reconcile totals after the worker is idle. A power loss clears the pending RAM queue. Sensor failures never enter this queue. Keep separate fault and timing evidence when interpreting a run.
