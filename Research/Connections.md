# What makes a reader current?

[Research](README.md) · [Connection decisions](../Idf/Connections.md)

## Replacing a reader

Run `./Research/Viewer/check.sh` with Bash and Node.js. The [test](Viewer/test.mjs) delivers previously captured [snapshots](Viewer/frames.json) to a fake socket and clock. It calls old handlers even after close or cancellation. Removing either the socket identity check or the timer identity check must make a test fail.

The [owner](Viewer/viewer.mjs) retires a socket before closing it. A replacement timer needs its own identity because the socket might still be current. The [panel](Viewer/panel.mjs) keeps the last report labelled as historical on pause. A reconnect only becomes ready after a valid reply. An explicit sensor fault can be a valid reply.

## First reply

In a separate Chromium loopback trial, four seconds after a replacement socket opened, the original page labelled the old 907 ppm value live. The revised panel showed refreshing until the 892 ppm reply arrived with an active warning. The first-response timer and the silence timer after a successful reply exercise different failure modes.

## Age and silence

On one simulated reboot the browser remembered generation 4 at 800 ppm. The rebooted monitor reached generation 2 at 1,200 ppm. Comparing generation alone discarded the new state. Scope ordering to a producer session and accept the first valid answer from the selected replacement.

A sensor timestamp belongs to the producer’s boot clock. A browser can separately time how long it has received no new reply. An old queued message may arrive just now. Label the age at encoding when that is all the protocol provides.

## Slow reader

One Linux receiver requested a small buffer, took a snapshot and stopped reading for 224 seconds. A second receiver kept reading while the C6 sent to both sequentially. In one trial a socket timeout read back as 200 ms just before a single send took 416 ms. Only 185 of 201 bytes reached TCP in that send. Measure the time a stalled peer occupies the shared worker. Two trials do not bound the next stall.

## Offline

A 4 MB C6 with SCD40 started with no Wi-Fi credentials. An 8 MB S3 Sense read the settings characteristic over BLE. Twenty reads matched, with valid edits retained across four resets. This proves startup without configured Wi-Fi for that profile. A configured station losing connectivity while running is a separate case.

## Long reads

On ESP-IDF 6.1.1 at ATT MTU 23, a C6 served a deterministic 100-byte snapshot to an S3. The test advanced the sensor model from generation 2, 999 ppm to generation 3, 1,000 ppm between fragments. On a new connection, after reconnect and after restarting the pair, the outcomes agreed.

| Peripheral callback | S3 result |
| --- | --- |
| Apply the offset before NimBLE applies it again | 56 bytes, successful completion |
| Append all the original bytes every time | Original snapshot, five parts |
| Re-encode from live state on each request | 100 bytes, old generation and new warning |
| Pin the original bytes at offset zero | Original snapshot, five parts, then the new snapshot on the next read |

At MTU 247 the value fit in one part and masked both problems. The [host exercise](LongRead/host.cpp) models the offset with a string in place of an mbuf. Check the [callback](LongRead/append.inc) and [pinned state](LongRead/frames.hpp) together. This fixture assumes one sequential reader.

## Length

On the double-offset path at MTU 23, changing a timestamp from 10 to 100 µs grew a different message from 109 to 110 bytes. The former returned 22 + 22 + 21 bytes with success. The latter returned 22 + 22 + 22 and then an invalid-offset error. The extra digit forced another request. Check exact contents, final status and the next read with real encoded lengths around every boundary.
