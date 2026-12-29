# Who can read, control or confirm a save?

[Handbook](../Handbook.md) · [Connections](Connections.md) · [Delivery](../Cpp/Delivery.md) · [Radio design brief](../Research/README.md#dedicated-security-review)

A technician has set a sign to 70% over WebSocket. A BLE viewer connects. Should the light change? In this application, **only an accepted command can take control**. Opening a connection, reading a value and holding a claim are separate decisions.

Use the original [connected light](../Examples/ConnectedLight/README.md) and radio examples on an isolated bench with synthetic data. Their names, addresses and session numbers help route work. To rely on a peer, establish its identity and decide what it may do. The two exercises below start from different assumptions about identity. Neither implements enrollment.

## Follow a command to the output

1. **Identify the peer.** A trusted adapter resolves an enrolled device on each connection. The request cannot choose that identity. Give the live connection a local token so a callback from its predecessor can be rejected.
2. **Check permission at use.** Look up the current grant before a write, private read or notification. A viewer can read without gaining control. Retire its sessions and credentials on revocation. Clear its active output if it was the owner.
3. **Check the command.** An authorized controller can still be busy, late or out of order. Apply the original receipt deadline even if work waited in a queue. Enforce expiry on the device during silence.

The [host panel](../Examples/ConnectedLight/Grants/grants.hpp) takes verified identities as inputs. One event loop must serialize the following decision with grant changes and the timer. The caller can distinguish a read-only refusal from a busy sign through `std::variant<Denied, control::Rejection>`.

<!-- excerpt: ../Examples/ConnectedLight/Grants/grants.hpp -->
```cpp
    [[nodiscard]] std::expected<void, Failure> write(
        light::Peer peer, control::Request request, light::Time received, light::Time now) {
        sign_.expire(now);
        const auto role = current_role(peer);
        if (!role) {
            return std::unexpected(Denied::stale);
        }
        if (*role != Role::controller) {
            return std::unexpected(Denied::read_only);
        }
        // Keep the original deadline, ordering and contention decisions.
        return sign_.set(peer, request, received, now);
    }
```

[Try the takeover](../Examples/ConnectedLight/Grants/README.md#follow-one-takeover). A command received at 509 ms is busy until 510 ms. Rechecking it then gives the second controller the sign until 1,009 ms. A viewer needs a grant change before a write can succeed. Revoke a device present on both transports and deliver its old callback after re-enrollment. Verify the other controller’s output survives.

The [object comparison](../Examples/ConnectedLight/Grants/README.md#measure-object-sizes) grew from 64 to 120 B on C6 and S3 for three grants, two live links and a generation counter. Budget transport state, enrollment and credentials separately.

## Where identity comes from

| Path | What the bench establishes | What to add before private use |
| --- | --- | --- |
| [BLE](../Examples/Control/Ble/main/peripheral.cpp) | The test name selects a candidate. The original characteristic permits open access. | Provide a deliberate commissioning step, such as a verified out-of-band exchange. Require authenticated pairing and encryption for protected attributes. Check the resolved bond and current grant on reconnect. [Bluetooth distinguishes authenticated and unauthenticated pairing](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host/security-manager-specification.html). |
| [HTTPS](../Examples/HttpsSample/README.md) or a secure WebSocket | A client can [check the server certificate](Connections.md#a-certificate-check-fails). | Configure the trust root and expected service name with [ESP-TLS](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/api-reference/protocols/esp_tls.html). Authenticate the client separately at the service and check its permissions. |
| [Seeed MM6108](../Examples/HaLow/Link/radio.c) | The example requests SAE, required management frame protection and one station. | Protect the application channel end to end. Authorize each viewer before releasing audio or frames. A station limit says how many can join. |
| [LILYGO T-Halow bridge](../Examples/HaLow/Lilygo.md) | The modem holds the radio configuration. In the [bridge trial](../Examples/HaLow/Bridge/README.md) the services ran on Linux. | Verify the actual service endpoints. Remove a replaced peer from the service and change the modem credentials when retiring network access. An S3 reset leaves the modem configured. |

Keep enrollment closed outside setup. Give each device or pair its own credentials. Keep private keys and passphrases out of source, shared images and logs. Plan for replacement before a device can accumulate work.

## Who may retire the front item?

A recorder saves a reading and restarts before replying. The writer still has that reading. The [raw LoRa delivery experiment](../Examples/LoRa/Delivery/README.md#follow-reading-4) exercises the retry with a trusted pair. Its CRC checks corruption. For an authenticated receipt, bind the message purpose, pair, enrollment epoch, run, reading ID and value together. A receipt means the receiver committed that specific effect and identity.

[Follow the offline receipt](../Examples/LoRa/Receipt/README.md). The recorder verifies a request before changing state. A duplicate returns the committed result. The writer verifies the receipt against its current front and saves removal before advancing. If either save is uncertain, stop advancing until the surviving state is known. Replacing an owner requires explicit reconciliation of outstanding work. Keep the old queue associated with its original owner and epoch.

Here both participants hold the same published test key. The [PSA MAC adapter](../Examples/LoRa/Receipt/main/psa.cpp) uses the [library verification API](https://arm-software.github.io/psa-api/crypto/1.2/api/ops/macs.html). Either key holder could produce either message. The value remains readable. For private readings choose an authenticated, confidential channel and budget its overhead.

From the workspace root, run the [grant checks](../Examples/ConnectedLight/Grants/README.md) and the [receipt checks](../Examples/LoRa/Receipt/README.md#reproduce-it) with their listed prerequisites.

```sh
./Examples/ConnectedLight/Grants/check.sh
./Examples/LoRa/Receipt/check.sh
```

The original CRC format used 20 bytes per message. The authenticated format uses 60. Two host adapters matched the wire fixtures and each handled 2,048 simulated lost replies. The C6 and S3 receipt images linked. Radio airtime, physical storage recovery, commissioning and device enforcement still need separate checks. Use the [review milestone](../Research/README.md#dedicated-security-review) before relying on real accounts, private media or control outside the bench.
