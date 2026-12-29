# Can the S3s exchange UART messages during Ethernet traffic?

**Both attempts under load stopped on the first request. All four controls without video also failed.** We confirmed overlap, but these six trials cannot establish whether video caused or worsened the failures. Check the UART exchange on its own before budgeting traffic alongside it.

On 20 December 2026, a pair of LILYGO T-Halow VER1 boards on the [isolated bridge](../README.md#physical-switch-layout) ran the [ordinary UART firmware](../../Uart/results/image.json). Each S3 used its own TX-AH module. The two modules reported 908 MHz, 2 MHz bandwidth and automatic rate selection. Ethernet remained connected throughout. Linux generated the [synthetic video and command traffic](../Video/README.md), without cameras or microphones.

## What each board observed

Each row was a fresh 20-request batch. The initiator is the radio role that ran PING. The [USB runner](../../Uart/trial.py) **stops reading both consoles at the first nonzero end** and resets the S3s. A count is the number of matching replies recorded before that stop. Unfinished requests and unread peer results remain unknown.

| Phase | Initiator | Replies | First recorded failure |
| --- | --- | ---: | --- |
| [Before](results/pre-sta.txt) | Station | 5 | AP echo ended with invalid response (264) |
| [Before](results/pre-ap.txt) | AP | 0 | AP timed out waiting for the first local modem acknowledgement (263) |
| [Video](results/busy-sta.txt) | Station | 0 | Station timed out after two locally accepted writes (263) |
| [Video](results/busy-ap.txt) | AP | 0 | AP timed out after two locally accepted writes (263) |
| [After](results/post-ap.txt) | AP | 4 | AP timed out at the first local stage of the next send (263) |
| [After](results/post-sta.txt) | Station | 12 | Station timed out at the first local stage of the next send (263) |

The station's busy trial is particularly useful. The AP verified request 1, submitted its reply, recognized the repeat and submitted the reply again. The station received no matching reply in time. The reverse trial contains no receiver activity after ECHO started. That leaves reception unresolved. For a command with side effects, [remember the result](../../Delivery/README.md) before replying so a repeat can return it safely.

## How we know the traffic overlapped

Each loaded run offered 400 synthetic 40 KiB frames with eight outstanding credits on shared TCP. It also sent 400 commands, all acknowledged. Command age measures scheduled creation to complete peer read. The frame count includes only verified frames. The source skipped the rest.

| UART initiator | Frames | Command p95 | First ACK observed | USB trial start | USB trial exit |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Station](results/busy-sta-events.txt) | [309](results/busy-sta.json) | 484.173 ms | 3.176344 s | 3.176416 s | 14.095591 s |
| [AP](results/busy-ap-events.txt) | [305](results/busy-ap.json) | 517.912 ms | 3.671247 s | 3.671566 s | 13.395461 s |

The last three columns use a single coordinator's monotonic clock relative to video launch. The [video sender](../Video/run.py) signaled after checking the first command ACK. Only then did the coordinator launch the USB trial. The final command could start no earlier than 399 × 50 ms + 25 ms = **19.975 s** after launch. Both USB trials had already exited then. Startup overhead only increases the margin. This brackets the trials within the video workload without aligning clocks across machines. It does not place a particular UART message next to any one TCP packet.

## Repeat and verify

Run `./check.sh` here on a host with Python 3.9+. It checks the [archive manifest](results/SHA256SUMS), [tests](test_alongside.py) missing, duplicate and contradictory records, then [replays](verify.py) the observed failure shapes and both [video captures](../Video/replay.py). Passing means the evidence agrees, even though each USB job exited with status 1. No hardware is needed.

To repeat on the dedicated bench, prepare the [UART pair](../../Uart/README.md#prepare-a-dedicated-pair) and verify the [separate Ethernet paths](../README.md#physical-switch-layout) before attaching Ethernet. Use the same USB selectors and ELF digest. Keep the cabling fixed. Run the table in order, with no injected faults.

1. For each row, run `"$runner" -Bu trial.py "$AP_ID" "$STA_ID" "$ELF" --ping "$role"` on the USB host with `role=sta` or `role=ap`. Save stdout and exit status separately. Confirm both final UART prompts before continuing.
2. For each video row, first launch `./tagged.sh "$TRUNK" 101 102 video --seconds 20 --kib 40 --credits 8 --path shared` from the bridge directory on the network host. Save stdout as JSON. Start the USB job as soon as stderr reports `First command acknowledged`. Let the video job finish even if UART fails.
3. Log both launches, the ACK signal and both exits on one coordinator in monotonic microseconds as in the event files. Keep new trials separate. Check the overlap bound again. A complete UART run uses the [ordinary replay](../../Uart/README.md#run-and-verify).
