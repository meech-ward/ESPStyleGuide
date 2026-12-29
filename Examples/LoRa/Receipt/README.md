# When may the sender drop a reading?

Follow [reading 4 on the two Wio boards](../Delivery/README.md#follow-reading-4). The recorder saved its new total, then rebooted before replying. Retrying recovered the result. That example trusts its peer. Here the writer also checks **who confirmed which save** before it removes anything.

This is an offline exercise. Both participants run inside one program, use a published test key and keep their records in RAM. The board image never starts a radio or opens flash storage. Keep the fixture out of deployed firmware. A message carries its value in clear text.

## Follow a lost reply

Start with [round_trip](main/exercise.hpp). The writer has two readings, a one and a zero. The recorder's sum ends at one even if the last observation goes missing. Watch the ID as well as the sum.

| Step | Writer's queue | Recorder's last ID and sum | Decision |
| --- | --- | --- | --- |
| Offer both | 1, 2 | 0 and 0 | Send only the front item. |
| Save 1 and lose the reply | 1, 2 | 1 and 1 | The writer has no confirmation yet. |
| Reopen both saved records and send 1 again | 1, 2 | 1 and 1 | Reply from the saved record without another write. |
| Save removal of 1 | 2 | 1 and 1 | The old reply cannot remove 2. |
| Save 2 and confirm it | Empty | 2 and 1 | The zero advanced the ID. |

The [three calls](main/receipt.hpp) share the existing [outbox and ledger](../../HaLow/Delivery/delivery.hpp). Each end has one serialized caller. `next_reading` reads the confirmed front. `record` checks the request before loading a candidate ledger, commits a new result and then produces the receipt. `retire` verifies the receipt, checks the exact front and commits removal. A failure returns `std::unexpected` with a reason. The caller can distinguish a refusal, a library error and uncertainty about storage.

### Why the failure path stops

When a save reports an error, the previous record **or** the new record might survive. Returning the old in-memory copy as current could apply the same observation twice. The [memory fixture](main/exercise.hpp) blocks subsequent loads after either outcome. A test supplies the known surviving record to reopen the owner. On a device, recovery would need independent evidence that the selected record is current. See [what the two-slot store can recover](../../HaLow/Delivery/README.md).

| Where saving failed | Old record survived | New record survived |
| --- | --- | --- |
| Recorder | Retry applies the observation once. | Retry returns the recorded result. |
| Writer | The same receipt can retire the pending item. | The old receipt leaves the next item alone. |

The fixture simulates reopening a known record. It cannot establish flash durability after power loss or detect rollback of the entire store.

## What the bytes mean

Each message has a 28-byte body and a full 32-byte HMAC-SHA-256 tag. The body starts with `RC`, version 1 and a purpose byte. Purpose 1 carries an observation. Purpose 2 confirms the recorder's commit. Six big-endian 32-bit fields follow in order — writer ID, recorder ID, enrollment epoch, run, reading ID and value. [Python](vectors.py) generates [two fixed wire images](main/vectors.hpp) independently of the C++ encoder.

This costs **60 bytes per message**, versus [20 bytes](../../HaLow/Delivery/delivery.hpp) in the original CRC format. One request and reply add 80 payload bytes before radio overhead or retries. Measure the effect on airtime and the reply deadline on the intended radio settings.

Both ends trust each other and share the same key. Either holder could construct either message. The authenticated purpose distinguishes the two operations. It cannot prove that the other device behaved honestly. A grant here is a configured pair and a key, with no enrollment protocol. Removing the grant blocks further processing. Keep a different key per pairing, bind the original pair and epoch to stored state and never reuse a run and reading ID within that enrollment for a new operation. A replacement cannot inherit the queue implicitly. Decide how to reconcile pending readings before changing owners.

## Reproduce it

Run from the workspace root with a C++26 compiler, Python and OpenSSL 3 or later including its development headers.

```sh
./Examples/LoRa/Receipt/check.sh
SANITIZE=1 ./Examples/LoRa/Receipt/check.sh
```

[Host checks](test.cpp) exercise all 256 possible eight-reading binary batches. Each first reply disappears, both sides reopen from saved copies and the writer retries. The checks follow every value, ID, running sum, write count and remaining queue length. They also cover revoked grants, changed owners, stale receipts, a different run, a conflicting value and uncertain saves on either side.

To run the [firmware adapter](main/psa.cpp) on the host, use the SDK checkout with submodules, CMake, Ninja and Python with Jinja2 and jsonschema. The script defaults to this workspace's SDK. Set `IDF_PATH` for another checkout. With uv installed you can isolate the two Python dependencies.

```sh
uv run --no-project --with jinja2 --with jsonschema -- ./Examples/LoRa/Receipt/check.sh psa
```

This compiles the SDK's TF-PSA-Crypto symmetric-only host profile and uses a temporary OS-generated seed file for that profile. The ESP builds use their own SDK configuration. The [OpenSSL adapter](host.cpp) and [PSA MAC API](https://arm-software.github.io/psa-api/crypto/1.2/api/ops/macs.html) must agree with both public fixtures. The PSA adapter imports a volatile key for each operation, checks the result and destroys the key before reporting success.

### ESP-IDF builds

```sh
# Activate your ESP-IDF environment first.
./check.sh latest
./Examples/LoRa/Receipt/build.sh c6-header
./Examples/LoRa/Receipt/build.sh s3-b2b
```

[The app](main/main.cpp) runs its own preflight and 100 local two-reading cycles. Its USB output reports total elapsed microseconds including key import and destruction, free internal heap before and after, and minimum remaining main task stack. Those two heap snapshots cannot measure peak allocation. The build commands never flash a board.

## Verification record

21 December 2026 UTC. The OpenSSL host tests passed in ordinary and address/undefined behavior sanitizer builds. The same 256 batches and **2,048 simulated lost replies** passed through the firmware's PSA adapter compiled for the host. Both implementations matched the Python request and receipt byte for byte.

Both images linked with ESP-IDF 6.1.1, Espressif GCC 15.2.0, GNU C++26 and GNU C23, `-Os`, exceptions and RTTI off, reproducible builds and an 8,192-byte main task stack.

| Build profile | Target | Flash | Application binary |
| --- | --- | ---: | ---: |
| `c6-header` | esp32c6 | 4 MB | 205,568 B |
| `s3-b2b` | esp32s3 | 8 MB | 207,376 B |

These are complete application file sizes, including test fixtures and binary padding. The profiles identify targets and flash layouts. Neither build uses a Wio driver. Verify the [recorded hashes](images.sha256) after both builds with `(cd Examples/LoRa/Receipt && shasum -a 256 -c images.sha256)`.

Device execution, key provisioning, radio delivery, power loss and runtime cost remain unmeasured for these images. The original [physical delivery results](../Delivery/README.md#measured-cost-and-outcome) apply only to the earlier trusted pair.
