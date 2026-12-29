# Can two wired hosts exchange data through the T-Halow pair?

**Yes.** [Twenty runs on two boards](results/physical/README.md) matched all 400 UDP replies and acknowledged 5 MiB over TCP. Median UDP round trip was 3.96 ms. A short radio outage interrupted UDP and slowed a live TCP connection. All three long outages exceeded the transfer deadline.

The [LILYGO VER1 setup](../Lilygo.md) uses Ethernet for application data. Both hosts compile the same [UDP probe](../Link/probe.cpp) and [TCP transfer](../Link/stream.cpp) as the Seeed firmware. No radio driver is needed on the hosts.

## Choose what has to arrive

Each test uses the same two radios and isolated wired endpoints. Start with the failure your application has to handle.

| Question | Evidence |
| --- | --- |
| What does a real stream look and sound like? | [Play the clean and overloaded H.264/AAC clips](Media/README.md) and compare five paced transport rates. |
| Can both sides start fresh connections repeatedly? | [60 alternating runs](results/endurance/README.md) verified 1,200 round trips and 15 MiB of TCP payload. |
| Where can an interrupted upload resume? | [Receiver-confirmed offsets](Resume/README.md) recovered an extra 64 KiB already accepted by the receiver. |
| Can all packets arrive but playback still break up? | [A 140 ms stall and two radio interruptions](Audio/README.md) separate missing audio from late audio. |
| Does a separate socket protect commands beside video? | [Compare 26 short trials](Video/viewer/index.html), then [check six longer runs](Video/README.md#do-those-results-hold-up-for-longer) for late arrivals. |
| Can UART messages and wired traffic share the radio? | [Two overlapping runs and four controls](Alongside/README.md) show failures on the S3s even when the Ethernet test is idle. |

## Build and test locally

From the workspace root on a POSIX host with a C++26 compiler and Python 3, run either check.

```sh
./Examples/HaLow/Bridge/check.sh
SANITIZE=1 ./Examples/HaLow/Bridge/check.sh
```

The [check](check.py) starts bounded listener and sender processes on `127.0.0.1`. It matches the run IDs on five UDP echoes and a 256 KiB TCP transfer. Senders must fail against a silent UDP peer and a closed TCP port. A passing check leaves the executable in `Examples/HaLow/Bridge/.build/bridge`. The last check determines which build is installed there.

## Use one Linux machine for both ends

One existing Ethernet cable can carry two tagged test VLANs. Put one VLAN interface in each of two Linux network namespaces, with distinct MAC addresses. That stops the OS from treating both IP addresses as local destinations. Each namespace runs one copy of the same executable. The default network namespace keeps the host's existing management connection.

Run the [isolated simulation](virtual.sh) as an ordinary user on Linux after building with `./check.sh`. It needs user and network namespaces, `ip`, `ss`, `ping`, `unshare` and `nsenter`. It creates a virtual trunk and switch inside a new network namespace, then models the wireless path with a software bridge. It has no physical interface. All the temporary interfaces disappear when the process exits.

```sh
cd Examples/HaLow/Bridge
./check.sh
./virtual.sh
```

On the Raspberry Pi 3B (GCC 14.2), the [simulation](virtual.txt) matched 20/20 UDP requests and a 256 KiB TCP transfer. Ping failed with the virtual bridge down before and after those checks. The [updated runner on Linux ARM64](virtual-linux.txt) also verified every reply and all 20 corresponding receiver rows, checked the same transfer ID at both ends of TCP, and saw both isolation checks pass. These runs exercise Linux. Neither measures radio latency.

### Physical switch layout

Use a dedicated data interface and a separate management path. Open a **fresh** management session and check the local address and return route from the server. A hostname can select the USB adapter you are about to isolate. Check active sessions on that adapter too. Record the port map, addresses, VLAN mode, all memberships, PVIDs, management VLAN, ingress checks, isolation, mirroring, loop protection and power settings. Export a private backup before changing the configuration.

On the [ES208GP](https://www.omadanetworks.com/us/business-networking/omada-switch-agile/es208gp/), enabling 802.1Q replaces the port-based VLAN setup. See the [Omada switch guide](https://support.omadanetworks.com/en/document/46791/). These are the assignments for our dedicated lab switch. Verify the actual ports and unused VLAN IDs on your equipment.

| Port | Purpose | Untagged VLAN and PVID | Tagged VLANs |
| --- | --- | ---: | --- |
| 2 | Radio A | 101 | None |
| 6 | Radio B | 102 | None |
| 7 | Dedicated USB Ethernet on the Linux host | 103, this port alone | 101 and 102 |
| 1, 3–5, 8 | Other ports and existing management uplink | 1 | None |

**Keep both RJ45 cables out until the switch is ready.** A paired radio on each side of one shared VLAN can close an Ethernet loop. Leave USB power, serial and antennas attached. Keep the management path outside the test, including the host's primary Ethernet.

1. Add the new memberships, then set each access PVID and the trunk PVID. Remove all three ports from every shared LAN, including VLAN 1. A port removed from its last VLAN may fall back to the default. A dedicated native VLAN keeps untagged trunk traffic on one port. Enable ingress checks. Admit only untagged frames on the device ports where supported.
2. Read back every membership and PVID, including the management VLAN and uplink. Save the isolated configuration **before** cabling so a switch restart cannot return both radios to the same LAN. Our firmware showed ingress checks but no separate frame admission setting. Use trusted test gear. An absence test between two endpoints cannot certify isolation from the management network.
3. Keep the trunk parent free of host addresses, DHCP, forwarding, IPv6 router discovery and routes. We moved the USB adapter into its own temporary network namespace, leaving host forwarding and the SSH route alone. [Run both endpoints](#run-both-ends-on-a-tagged-linux-interface) there. First require isolation, then connect one radio per access port. For the strongest control, take down the radio association with both Ethernet cables in place, require isolation again and verify delivery after rejoining.
4. **Unplug both RJ45 cables before restoring any shared VLAN.** Restore the original LAN membership, reset PVIDs, delete temporary memberships and reinstate the original mode. Verify and save the restored settings. Return the adapter to its original namespace and check its addressing and the management route.

## Exercise the isolated bridge

Use a separate host on each RJ45 cable or one isolated namespace per side as described above. Put `192.0.2.1/24` on the AP side and `192.0.2.2/24` on the station side with no gateway or other path between them. Build locally on each physical host. From `Examples/HaLow/Bridge`, run each row independently. Start the listener first.

| Test | AP side | Station side |
| --- | --- | --- |
| UDP | `.build/bridge udp listen ethernet` | `.build/bridge udp send ethernet` |
| TCP | `.build/bridge tcp listen ethernet` | `.build/bridge tcp send ethernet` |

### Run both ends on a tagged Linux interface

The [tagged test](tagged.sh) needs permission to create network namespaces and VLAN interfaces. It creates both interfaces directly in temporary namespaces, each with its own MAC address. It disables forwarding and IPv6 in those namespaces before attaching either endpoint. It leaves the parent as supplied. Check that the parent is up, isolated and unmanaged by host networking first. Confirm the switch configuration and use the actual interface and VLAN IDs. The test does not configure the switch.

Run the first command before connecting the radios, then the second with both connected. Break the path and repeat the first check. Each command runs in the namespace containing the trunk. The VID order sets the logical listener and sender roles. Reverse the IDs to test the other direction. Capture the physical AP orientation separately if it matters.

```sh
./tagged.sh "$TRUNK" 101 102 isolated
./tagged.sh "$TRUNK" 101 102 pair
./tagged.sh "$TRUNK" 101 102 isolated
```

A failed ping can hide a one-way path. The isolation check requires carrier, clears previous neighbor entries, then checks **each direction**. The sender must fail to resolve the target by ARP and get no ping reply. The other side must learn no entry for the sender. This catches a request that leaks across even if its reply cannot get back. The [virtual exercise](virtual.sh) runs the three commands over a virtual Ethernet pair. Explicit VLAN removal before namespace teardown lets the next invocation reuse the same IDs immediately.

To [reproduce the one-way failure](results/one-way.txt), run `./virtual.sh --one-way`. A Linux software bridge lets requests enter from VLAN 102 but blocks the return path. The script reverses the endpoint assignments and checks that the isolation test rejects both arrangements for the right reason. Each sender fails to resolve its peer, while the receiver still learns the sender’s address.

On 20 December 2026, the [two-way absence check](results/before.txt) passed on the physical lab switch with no radio Ethernet path. The [complete simulated run](results/virtual.txt) passed both absence checks, all 20 UDP echoes and the 262,144-byte TCP transfer on Linux ARM64. Check the original stdout files offline with the same validators as the live runner. Use `pair` for a single connected run.

```sh
python3 -B replay.py isolated results/before.txt
python3 -B replay.py virtual results/virtual.txt
```

If the namespaces are already prepared on the same Linux machine, run the [paired check](run_pair.py) with a process ID from each, AP first. It opens the listener, starts the sender and validates the captured output. For UDP it closes its listener after verifying 20 echoes. For TCP it checks readiness through `ss` so it does not consume the single connection. The command leaves the switch settings and interfaces alone.

```sh
python3 -B run_pair.py "$AP_PID" "$STA_PID" > pair.txt
```

The `ethernet` and `ethernet-long` profiles use these addresses. The listener binds the AP host address, never a wildcard. The sender checks the selected source address before starting. Keep the route stable throughout. These probes have no application authentication. Keep both hosts isolated and allow the two test ports only between them.

- **UDP 42222** echoes for 45 seconds. Wait for `UDP READY`. Each sender makes 20 requests with 100 ms gaps and a 750 ms reply deadline. A listener that expires normally can have zero traffic. Require 20 matches on the sender and matching run and sequence numbers at the receiver.
- **TCP 42223** accepts one connection. Both roles have a 30 s budget including accept or connect. Require the same run ID, 262,144 bytes and zero error on both sides. The shared code labels the listener `ap` and the sender `station`.

## Interrupt a transfer

Start with [a configured US bench pair](../Uart/README.md#prepare-a-dedicated-pair) and separate Ethernet VLANs as above. The [USB helper](outage.py) runs on the machine controlling both radios. It needs the two existing USB selectors and the exact [S3 ELF digest](../Uart/results/image.json). Run from this directory, keeping the adjacent Uart directory available. On a different host, keep the tagged test ready in the isolated namespace.

1. Run `./tagged.sh "$TRUNK" 101 102 udp-long` and `./tagged.sh "$TRUNK" 101 102 tcp-long` separately with the AP up. Expect 60 validated replies and an acknowledged 4 MiB transfer. These use the same sockets, payload checks and deadlines as the short runs. The long UDP listener has a 75 s budget.
2. On the USB host, run `python3 -B outage.py "$AP" "$STA" "$ELF" --interrupt --seconds 32`. This changes a radio setting twice. When `offline begin` appears, run `./tagged.sh "$TRUNK" 101 102 isolated` on the network host. Leave both Ethernet cables in place. Check both disconnection observations, return of the AP and a fresh `pair` transfer.
3. To interrupt a live transfer, add `--lead 4` to the USB command. Start **one** long probe when `traffic begin` appears. The helper waits four seconds before changing the AP into a station. Use a fresh run for each protocol. Record the USB stream and the probe’s stdout, stderr and exit status. The hold starts after both radios report disconnected. Resetting the S3s and waiting for association add time to the outage.
4. A missing UDP reply or failed TCP exchange still exits nonzero in a deliberate outage. Check sequences, echoed requests, verified bytes and errors on both sides. Run a new connection after a deadline. Never resume at the sender’s local byte count.

If control fails, check the actual roles before another write. The helper checks the AP independently if a station failure prevents normal cleanup. It keeps the original failure visible. An interrupted host or an unavailable AP can still leave two stations. Use [the resume procedure](../Uart/README.md#prepare-a-dedicated-pair) only for the same saved pair. Recheck delivery on the intended path.

**Observed on macOS with Apple Clang 21.0.0.** Both optimized and sanitized checks passed on loopback. [Physical results and offline replay](results/physical/README.md) cover the separate Linux bridge and the USB controls.
