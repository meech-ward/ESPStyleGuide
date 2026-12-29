# Does the short bridge test hold up in both directions?

On 20 December 2026, 60 consecutive runs returned **1,200 of 1,200** UDP probes and confirmed **15 MiB** over TCP. These are fresh connections on the [isolated LILYGO pair](../physical/README.md). This checks repeated starts over minutes. It gives no estimate of multi-day uptime.

| Sender → receiver | Captures | UDP median | p95 | Max | TCP min | Median | Max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VLAN 102 → 101 | 30 odd | 4.138 ms | 8.223 ms | 24.199 ms | 4.020 | 4.719 | 4.799 |
| VLAN 101 → 102 | 30 even | 4.004 ms | 7.949 ms | 39.590 ms | 2.865 | 4.736 | 4.848 |

Each sender measured 20 round trips, then sent 262,144 deterministic bytes on a new TCP connection and waited for the peer to verify them. TCP rates are decimal Mbit/s of application payload. The [summary](../../summary.py) checks both endpoints, rejects reused run identifiers and reports nearest-rank p95 across individual replies. The direction comes from the alternating port assignments. The endpoint labels in the text files follow the software roles in either direction.

To reproduce on the [verified trunk](../../README.md#physical-switch-layout), run `./tagged.sh "$TRUNK" 101 102 pair` for odd runs and reverse the two VLAN arguments for even runs. We used the first static x86-64 executable from the [original build](../physical/README.md#replay), SHA-256 `7924470588dfeee4a8925e86f3e3a52865e2e4db1249f898d3e3e3dda3a6b18d`.

Replay from this directory without connecting to the lab.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B ../../summary.py --count 60 soak??.txt
python3 -B ../../summary.py --count 30 soak?[13579].txt
python3 -B ../../summary.py --count 30 soak?[02468].txt
```
