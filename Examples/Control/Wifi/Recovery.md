# Recording through a sensor failure

[Three-board trials](Recovery/README.md) · [Physical SCD40 history](Recovery/Run2/history.html) · [Simulated failure](../../AirStation/History/viewer/simulated.html) · [Receiver](exercise.py)

**A complete set of sample IDs can hide a sensor outage.** When the sensor fails after two readings of four, two numbers have been assigned. Recording both IDs preserves everything produced. Two requested readings are still absent. The [history viewer](../../AirStation/History/viewer/README.md) shows those counts separately.

## Use one database per board

On the isolated bench, run the Python 3 receiver from this directory. Use the boot token from the sender or a previous probe. A probe also takes over the command connection. Keep other controllers closed.

```sh
python3 -Bu exercise.py "$IP" --acquire 6 --expected-boot "$BOOT" --db readings.sqlite
```

If the connection fails, reconnect using the same database and boot token.

```sh
python3 -Bu exercise.py "$IP" --resume --expected-boot "$BOOT" --db readings.sqlite
```

- `--start 6` starts a batch without consuming it. The queue is finite and may fill before the receiver returns. Resume before starting the next batch.
- `--acquire`, `--start` and `--resume` use `history-<boot>.sqlite` in the working directory if `--db` is omitted. An explicit path lets one board keep multiple boots together. The sample key is the full boot token and sequence number.
- A resume can also adopt an incomplete run from [sensor_trial.py](sensor_trial.py). Supply the original database. If it contains no record of this boot, the receiver requires `--expected-boot`. After a board reset, unacknowledged samples in RAM are lost.
- **A recovered batch can still exit 1.** The receiver stores what the sender retained and reports the original sensor error with the shortfall. A new acquisition can then run. Repeating resume reconciles the same observed batch. A payload conflict or missing acknowledged row stops the receiver before another ACK.

## What survives a disconnect

1. Reserve an attempt ID in SQLite before START. Each new request gets its own ID, including consecutive attempts that produce no readings. The first sequence can therefore repeat.
2. Verify the current boot and PROGRESS. When resuming, read the FIFO head before checking the acknowledged prefix. A saved but unacknowledged row must never stand in for a missing earlier commit.
3. Commit each sample and the attempt's stored count in one transaction, then acknowledge the sequence. If the ACK or its reply is lost, a replay with the same identity must match all fields including the sender timestamp.
4. Record the terminal batch outcome independently of the queue. For a reconciled batch, `stored + dropped == offered`. The difference `requested - offered` counts measurements that never received IDs. A sensor cleanup error may leave that difference at zero.

The `attempts` table records the receiver's observations. A null outcome means it never observed completion, for instance after a reset. An error of zero means successful sampling. It takes a separate count check to show all retained rows reached SQLite. A receiver that never saw a request cannot reconstruct it from sequence spacing. The sender exposes only its most recent PROGRESS and no stable batch ID. Keep one receiver in charge. Multiple identical zero-reading attempts started elsewhere cannot be distinguished after the fact. With queue loss the sender provides a drop count, so the exact missing IDs come from the database.

## Check offline

From the workspace root, use the standard library tests.

```sh
python3 -B Examples/Control/Wifi/test_recovery.py
python3 -B Examples/AirStation/History/viewer/test_report.py
python3 -B Examples/Control/Wifi/Recovery/replay.py
python3 -B Examples/Control/Wifi/Recovery/test_replay.py
```

The receiver tests cover disconnections before removal and after removal, repeated zero-reading failures on a fresh database, a changed boot, a changed timestamp, queue drops, and a cleanup error after all readings. In the [14 December 2026 host run](results-recovery-host.txt), the simulated SCD4x failed after reading 3 of 8. The first row was already committed. Resume saved all three rows and reported error 264. The next two readings succeeded during the same boot. The transcript keeps the sender faults, recovery results and exit codes, omitting local paths and the first client's traceback.

The original simulation used a private test harness. For a repeatable firmware check here, run the [sampler test](SamplerTest/README.md). Use the [sensor trial](Recovery/README.md) to compare the host result with a physical bus failure.
