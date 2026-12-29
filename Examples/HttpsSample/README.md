# Five synthetic samples over verified HTTPS

A XIAO ESP32-C6 sends generated values to a private Pi fixture on port 8443. One request owns one ESP-IDF HTTP client. The Pi can commit a value, lose the response and recognize the retry. The board can also reject an unusable response after the server has committed. No sensor, account or cloud project is involved.

[Caller](main/main.cpp) · [One request](main/transfer.cpp) · [Response policy](main/protocol.hpp) · [Pi fixture](serve.py) · [Station startup](../components/bench_wifi/include/bench_wifi.h)

## Run inside the isolated lab

Use a Pi with Python 3.9 or newer, OpenSSL 3 and an accurate clock. Copy only `serve.py` to it. Start a fresh process and a fresh private directory for each trial. Set `PI_IP` to its IPv4 address on the test network.

```sh
d=$(mktemp -d)
python3 -Bu serve.py --bind "$PI_IP" --ca-out "$d/ca.pem"
```

Wait for `READY port=8443`. The fixture creates a one-day certificate for `telemetry.test` signed by a temporary test CA. It verifies the name and chain using [OpenSSL](https://docs.openssl.org/3.5/man1/openssl-verify/). The temporary key files are removed after loading the server's TLS context. The one public CA certificate is copied out for the board. Keep this process running while you build, flash and provision the board. It exits when the final request completes and outstanding handlers finish, or after about 30 minutes of waiting. If that window closes, start a fresh process and rebuild with its new CA.

Transfer only the public `ca.pem` over the trusted bench connection. Put it outside the source tree and set `CA_FILE` to its path. Build from the workspace root with the active ESP-IDF.

```sh
./Examples/HttpsSample/check.sh
# Activate your ESP-IDF environment first.
./check.sh https "$CA_FILE"
```

1. Flash the [C6 profile](../Bench/README.md) using the bootloader, large partition table and application from `Examples/HttpsSample/.build/esp32c6`. Pass `--ca "$CA_FILE"` to both `flash` and `join` to [check the embedded certificate](../Bench/README.md#check-the-exact-https-image) against the current Pi fixture. The embedded public CA varies with each run, so record the actual verified ELF digest.
2. At `TIME READY` send `CLOCK <unix-seconds>` using a clock synchronized with the Pi. For example, use the bench console arguments `--send "CLOCK $(date +%s)" --until '^TIME OK'`. The one startup task reads only the test clock before it hands USB input to the station. There is no competing console task.
3. At `WIFI READY` use the normal private USB JOIN flow. Once connected, send `SOURCE <Pi IPv4>` and capture the console through `HTTPS PASS` or `HTTPS FAIL`. The firmware runs once. Keep the Pi transcript through its own final line.

## What to check

The [offline server check](test_server.py) runs the actual HTTP handler twice with in-memory streams. It submits the duplicate during the first delay. At that point the first write must already be visible, and the first handler must have released the store lock.

The request is a PUT to `/samples/<sequence>` with a fixed generated text payload. The server's dictionary uses the sequence as its key for one run. It rejects different data for that key. A duplicate returns the original acknowledgement. Each PUT line records the server's decision before the response goes out. Its byte count describes the prepared reply. Check the matching C6 event to establish receipt.

| Sequence | Server action | Expected client outcome |
| --- | --- | --- |
| 1 | Store and acknowledge | Accept exactly `ACK 1` and a newline |
| 2 | Return 503 before storing | Retry once and get an acknowledgement |
| 3 | Store and delay the response by six seconds | Time out waiting for headers, retry once and receive an acknowledgement for the existing entry |
| 4 | Store and announce a 128-byte response | Reject its length without copying it to the 16-byte application buffer |
| 6 | Present the same certificate when the client expects `different.test` | Require certificate verification to fail. Confirm the requested name independently on the Pi. Send no HTTP request and make no retry |
| 5 | Accept a fresh connection with the correct name | Store and acknowledge |

The [HTTP stream API](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/protocols/esp_http_client.html) separates opening a connection, writing a request, fetching headers and copying a bounded reply. Only 503 and the post-write header timeout are eligible for one retry after 250 ms. A valid acknowledgement requires 200, explicit length of 1–16 bytes, a complete body and an exact sequence match. The SDK may have received response bytes while parsing headers. The 16-byte bound applies to the application copy. The three-second timeout is per operation. It does not bound the duration of a whole connection.

## What the two callers share

Both this [standalone exercise](main/main.cpp) and the [sensor uploader](../Control/Wifi/Upload/main/upload.cpp) compile the same [transfer.cpp](main/transfer.cpp). The [interface](main/transfer.hpp) exposes a synchronous `telemetry::put` for a single attempt. Pass a stable reading, the configured address, the expected certificate name and a fresh `Trace`. The returned `std::expected<void, Failure>` tells the caller whether the matching acknowledgement arrived. The trace preserves the status, response length and SDK errors for diagnosis. A local `std::unique_ptr` with a cleanup function releases the HTTP client on every return.

The caller owns sample identity, retry scheduling and destination changes. This exercise can wait on its main task. The sensor uploader puts a copy of the reading and its destination generation on a bounded queue. Its worker can wait for a response without holding the sampling lock. An already committed write can survive a change of destination. The worker checks that the selection is still current before repeating an attempt.

## What happened on the XIAO ESP32-C6

The final standalone image produced the same Pi transcript as the first successful version. Of eight attempts, seven reached HTTP. The Pi stored five values, recognized one duplicate and observed a failed handshake for the different server name. Sequence 2 succeeded after the 503. Sequence 3 timed out after the write and its retry acknowledged the existing value. Sequence 4 was stored even though the board rejected its reply. The client made no retry after the certificate refusal at 6. Sequence 5 then succeeded on a fresh connection.

| Standalone version | Attempts with valid ACKs | Timed-out attempt | Minimum internal heap | Stack margin | Application size |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shared transfer.cpp · [C6](results/shared-board.txt) · [Pi](results/shared-peer.txt) | 495,113–513,301 µs | 3,446,971 µs | 278,352 B | 8,768 B | 993,760 B |
| Before sharing · [C6](results/verified-board.txt) · [Pi](results/verified-peer.txt) | 484,101–1,868,188 µs | 3,446,186 µs | 278,336 B | 8,816 B | 993,744 B |

Each range covers four attempts with valid acknowledgements. Timings include opening the TLS connection and cleaning up the client. Heap and main task stack figures are the lowest reported margins. Both images used a 12,288-byte main task, 1,536,000-byte partition, ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, size optimization, exceptions and RTTI off. Each run used a fresh CA. These two trials confirm behavior across the code change. They do not isolate the cost of a separate translation unit.

The [paired replay](replay.py) checks all three trials, including the failed assertion below. It verifies the firmware identifiers, event order, attempts, server effects, measured times, watermarks and distinct endings. [Negative tests](test_replay.py) reject 1,340 single edits without relying on the file digests. The replay is specific to these captures. For fresh runs, require both live PASS lines and compare outcomes using the sequence table. Timing, memory margins and firmware digests can vary.

## Why the first assertion failed

The [first C6 recording](results/first-board.txt) ended in `HTTPS FAIL`. The [Pi recording](results/first-peer.txt) stops at the rejected handshake. That firmware required the common-name mismatch flag. The C6 returned `tls=9984 flags=0` despite the TLS handshake failing with `-0x2700`. Zero flags here do not establish successful certificate verification.

[ESP-TLS in 6.1.1](https://github.com/espressif/esp-idf/blob/v6.1.1/components/esp-tls/esp_tls_mbedtls.c#L297-L310) records the magnitude of the handshake error and only collects certificate flags when the peer certificate is available. This build leaves `CONFIG_MBEDTLS_SSL_KEEP_PEER_CERTIFICATE` off. The [included mbedTLS implementation](https://github.com/espressif/mbedtls/blob/ce3f3485a121c100f58f36d700cb35b060f6e866/library/ssl_tls.c#L3015-L3026) returns null from that query. The client now requires [the certificate verification failure code](https://github.com/espressif/mbedtls/blob/ce3f3485a121c100f58f36d700cb35b060f6e866/include/mbedtls/x509.h#L67) for this test. It never retries an open failure. The code alone cannot tell us which certificate property failed. The Pi independently saw the changed server name in the handshake and the failure. An ordinary connection succeeds on either side of that handshake on the same server.

The first firmware also logged the raw header result as a negative length and treated the console's leading framing newline as an invalid clock. The repeat ignores empty clock lines and keeps the SDK error in `header_error`, with `length=0` when there were no headers. Each recording includes the verified firmware digest, clock response, lease with its address removed and all client events after selecting the peer. The Wi-Fi driver’s radio identifiers are redacted. Captures omit the console commands and setup diagnostics.

## What this establishes

The client supplies only the test CA for this connection. It dials the configured IPv4 address and uses [ESP-TLS server name verification](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/protocols/esp_tls.html) for `telemetry.test`. It explicitly enables [certificate date checks](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/kconfig-reference.html#config-mbedtls-have-time-date). It blocks redirects. A new fixture has a new trust anchor and requires a fresh firmware build.

The [sensor fixture](../Control/Wifi/Upload/serve_mixed.py) reuses this server for five real readings. It validates the sequence and CO₂ reading together and requires identical values on a retry, even when the previous response was a 503. The synthetic example retains its original transcript format.

The USB clock assumes a trusted operator. Only the server has a certificate. Any reachable client can submit test traffic. The dictionary forgets everything on process exit. This lab covers synthetic data, bounded replies and duplicate effects within one run. Before real identities, private data or external access, arrange a [dedicated review](../../Research/README.md#dedicated-security-review).
