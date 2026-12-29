# A rejected upload and a recoverable recorder

A C6 running [Upload](../) sampled the SCD40 five times. Its first HTTPS handshake failed. All five readings still reached the BLE subscriber and the HTTP display. The Pi recovered all five through the independent WebSocket recorder.

## What failed

The [sender and relay](relay.txt) recorded `mbedtls_ssl_handshake returned -0x2700`. The [Pi fixture](peer.txt) saw a TLS failure and no PUT. The relay treated the board diagnostic as fatal and cleared the destination. The [later counters](receiver.txt) show one upload invalidated by the source change, four skipped, zero sent and zero retries. The one invalidated attempt counted as `stale` because the destination changed before the worker classified the result. A zero `failed` counter alone would have missed the error.

The operator inspected the app binary before rebuilding and found the previous public CA embedded in place of this run's CA. The flash record identifies ELF `8a2d96fc…`. The original binary (SHA-256 prefix `1402a686290fecc`) was overwritten, so the replay can verify the rejection and recovery only. The TLS diagnostics alone cannot distinguish a wrong CA from other certificate verification failures.

| Public input | SHA-256 of the PEM file |
| --- | --- |
| Prior fixture | `f6d1b95cbb2f4ce78d65c09318485db4f10b14abd4fc7c10f8a4e8ded2580fc8` |
| Intended fixture | `937f5d53560625ae4e914d209c46a84d151ca06e14c0ea00e9dc3a9df5ee6c0c` |

Check the selected public CA against the **finished image** before flashing. Keep certificate verification enabled.

## Why resume worked

The recorder commits before sending an ACK. The [first database](history.txt) already held IDs 1, 2 and 3. The C6 reported five offered, none dropped and three pending. Only two had been removed. ID 3 therefore belonged to both the durable prefix and the pending queue.

On the same boot, [exercise.py](../../exercise.py) with `--resume` recognized the duplicate ID 3, verified that the pending value matched the saved row, acknowledged it and committed 4 and 5. The [recovered database](recovered.txt) contains exactly five rows and one attempt. The [BLE log](sense.txt) supplies an independent value check for each reading. The [display log](panel.txt) shows two HTTP timeouts at polls 1 and 11, recovery through ID 5 and a transition to STALE at 12 seconds. Its rows identify states and sequence numbers only.

## Replay offline

Run from this directory with Python 3 and the workspace examples available.

```sh
python3 -B replay.py
python3 -B test_replay.py
```

The replay rebuilds a temporary SQLite database from the first export. It models the pending FIFO from the final export and runs the actual receiver's resume and drain functions. The capture contains the before and after states. Individual resumed ACKs are reconstructed. Negative tests change the already committed head, remove observations and substitute contradictory counters and states.

The text exports use table column order with `ATTEMPT` and `SAVED` prefixes. Each board log starts with the ELF line from its flash report. USB and Pi logs retain the relevant application output with network addresses redacted and trailing spaces trimmed. The relay log ends at the failed trial. The receiver log combines the subsequent status query and resume session.
