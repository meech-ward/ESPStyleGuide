# What crossed the LILYGO Ethernet bridge?

**All 400 UDP replies matched. Twenty TCP connections delivered and acknowledged 5 MiB.** One live TCP connection survived a brief interruption. Three longer interruptions exhausted the deadline. First check the result of the current operation, then decide whether the next one needs a new connection.

On 20 December 2026 we used the [pair of LILYGO T-Halow VER1 boards](../../../Lilygo.md) with both antennas, USB power and two RJ45 cables on the US bench. The TX-AH radios reported 2 MHz, automatic rate selection, 6 dBm, WPA-PSK and firmware 1.6.4.3-28977. The association readbacks were 908 MHz. The [ESP32-S3 firmware](../../../Uart/results/image.json) carried control commands over USB. **Linux sent and received the Ethernet payloads.** These numbers describe the complete bench path. They cannot predict range, MCU networking throughput or a camera frame rate.

## Ordinary operation

A [dedicated trunk and two Linux namespaces](../../README.md#physical-switch-layout) put the endpoints on different Ethernet segments. The switch reported 100 Mbps on both board ports and the USB Ethernet port. Only the radio pair joined the segments in this setup. The endpoints used different MAC addresses and no gateway. A [two-way test before cabling](../before.txt) and a [second test while the radios were disconnected](lastcut.txt) found no direct wired path.

| Sender to receiver | UDP matches | Median round trip | p95 | Max | Median TCP payload rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| VLAN 102 → 101 | 200/200 | 4.06 ms | 7.91 ms | 9.93 ms | 4.68 Mbit/s |
| VLAN 101 → 102 | 200/200 | 3.92 ms | 7.83 ms | 28.95 ms | 4.72 Mbit/s |
| Both | 400/400 | 3.96 ms | 7.91 ms | 28.95 ms | 4.71 Mbit/s |

We alternated directions from [link01](link01.txt) to [link20](link20.txt). Odd numbers sent from 102 and even numbers sent from 101. The executable calls the receiver `ap` and sender `station` in either direction. The physical AP’s cable was not identified. Each run created fresh endpoints and started with 20 UDP requests of eight bytes each, a 100 ms gap and a 750 ms deadline. The [summary](../../summary.py) pools replies and uses nearest rank for p95. Each TCP rate divides 262,144 payload bytes in bits by the sender’s elapsed microseconds, from connection establishment through application acknowledgement and EOF. The receiver checks every byte, run identifier and length. Rates ranged from 4.21 to 4.80 Mbit/s.

## Remove only the radio path

With Ethernet cables still connected, [the USB helper](../../outage.py) temporarily changed the AP to a station and checked both radios. The [first capture](cut1-combined.txt) ends early. The wired test [found no path](cut1-wired.txt), but restoration lacked an acknowledgement. A fresh read found two disconnected stations. A [second path check](held1.txt) passed before [explicit resume](resume1.txt) re-established the pair. Count this as a manual recovery.

The next two attempts [completed](cut2-combined.txt) and [repeated](cut3-combined.txt) after reopening the USB relays during recovery. The [wired](cut2-wired.txt) [checks](cut3-wired.txt) failed to resolve either peer as expected. The first three wired logs have no independent timestamps. Two new runs per attempt, [rejoin01](rejoin01.txt) through [rejoin06](rejoin06.txt), matched all 120 replies and acknowledged 1.5 MiB.

The final [timestamped control](lastcut-events.txt) started the bidirectional isolation check when both radios reported disconnected. The test completed 11.19 s later, within the 32 s hold. Both [still reported disconnected](lastcut-usb.txt) before the AP was restored. [Forward](afterlast.txt) and [reverse](lastreverse.txt) probes then passed. The timestamps use one coordinator’s monotonic clock. They include SSH and scheduling delays. A process completion timestamp records when the coordinator noticed it.

## Drop the link while data is moving

The [extended probes](../../README.md#interrupt-a-transfer) start on the USB helper’s `traffic begin` signal. The helper waits four seconds before withdrawing the AP. Hold time starts after disconnection is observed. Role changes, USB checks and reassociation take additional time.

- [UDP baseline](baseline-udp.txt) matched 60/60. During a [three-second hold](udpcut-usb.txt), [requests 28–35](udpcut.txt) had no observed echoes and expired. Request 36 succeeded on the same socket. The remaining replies matched through 60. The runner correctly failed the batch despite recovery. A [fresh pair](recoverudp.txt) passed.
- [TCP baseline](baseline-tcp.txt) delivered 4 MiB in 7.64 s. The [same size](tcpcut.txt) completed in 20.52 s across a [two-second hold](tcpcut-usb.txt). Both ends kept the connection and the receiver verified all bytes. The [next run](recovertcp.txt) passed too.
- Three 32 s holds exceeded the 30 s TCP budget. Both endpoints reported Linux error 110, a timeout. Each fresh connection started from the beginning with a different run ID and acknowledged all 4 MiB.

| Timed-out transfer | Bytes accepted locally | Bytes verified at peer | Fresh 4 MiB |
| --- | ---: | ---: | ---: |
| [First](tcpexpire.txt) | 1,385,736 | 990,432 | [8.08 s](newtcp.txt) |
| [Second](tcpagain.txt) | 2,241,504 | 1,653,616 | [7.68 s](newagain.txt) |
| [Third](tcphold.txt) | 1,681,128 | 1,326,368 | [8.07 s](newhold.txt) |

**Do not use the local byte count as a resume offset.** A caller that needs resumable delivery needs a receiver-confirmed position and transfer identity. For a command with side effects, keep enough state to recognize a duplicate. The [UART exchange](../../../Uart/results/README.md#three-ordinary-failures-on-20-december) showed the opposite uncertainty, where a peer verified a reply whose sender missed its local acknowledgement.

## What failed in the controller

The [first long outage](tcpexpire-usb.txt) lost a USB prompt. Resetting the S3 left the AP at its command prompt, so an attempted role write lacked a working relay. [An explicit resume](resume-expire.txt) was needed. We changed cleanup to verify and reopen the AP alone when control fails. A [deliberate host exception](injection.txt) after the AP prompt and before checking the station still reached the caller. The [next exchange](recoverinject.txt) passed without manual recovery.

We also gave the two prompts a shared two-second deadline and separated missing input from a wrong image. In the [second long outage](tcpagain-events.txt) control still failed, this time with a missing or incomplete AP prompt. Independent cleanup restored connectivity. A separate role check and [new application run](recoveragain.txt) succeeded. The [final helper](../../outage.py) resets the S3s to their prompts **before** the quiet interval. Both the [third long transfer](tcphold-usb.txt) and final isolation experiment recorded complete control sequences. This does not establish why prompts went missing. The TX-AH modules stay powered during S3 resets. A physical cable pull under load and a cold boot remain untested.

## Replay

From `Examples/HaLow/Bridge` run the following offline. Keep [the archive manifest](SHA256SUMS) with the captures. The USB and network records are separate witnesses. A successful control exit does not imply a successful transfer.

```sh
./check.sh
python3 -B summary.py --count 20 results/physical/link??.txt
python3 -B summary.py --count 10 results/physical/link?[13579].txt
python3 -B summary.py --count 10 results/physical/link?[02468].txt
python3 -B verify_outage.py
```

The Linux host used GCC 15.2.0 on x86-64 in Alpine 3.24.1 with the [build flags](../../check.sh) and `-static`. The first executable had SHA-256 `7924470588dfeee4a8925e86f3e3a52865e2e4db1249f898d3e3e3dda3a6b18d`. To reconstruct that version, apply the [reverse patch](steady.patch) with `patch -p0` in a disposable copy of Bridge. The extended executable had SHA-256 `44578ba5e9323d5fddf72066be35cc7ad66b8888901c4239b79a49ab98fc40af`. It produced the 60-request and 4 MiB logs. Short follow-ups kept using the first executable. No changes to the S3 application or radio firmware were needed.
