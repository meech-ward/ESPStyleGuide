"""Compare the ordinary SCD40 sender with one redirected to a vacant I2C address."""
import argparse
from pathlib import Path

from replay import (Events, FLASH, HERE, PANEL, begin, display, fingerprint, history, load,
                    notify, require, sample, saved, subscriber, timing)


SENSE = "079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f"
RUNS = {
    "Normal": ("98269234da82eaac",
               "ed72641f3b24013a549b07d9d2f79ffe7c10cfdda2310aa936e9a0fa6b6e6eed",
               "e633cf7867fa1d94e50208fe86c202ee85a5bb85694fe4cf70ce38e4ec17d53a"),
    "Nack": ("a8fcb6d0b87a886e",
             "57effae650609be9a91eed7cfd904ed6629ef58f7b8cb063dd1f5a733d8167e5",
             "10c9dc23858da5bfe0d5ee4695304c3ae854977ca06817f88273081c35c0f263"),
}


def receiver(text, boot, nack):
    events = Events(text)
    snapshots = {}
    requested, error = (4, 264) if nack else (2, 0)
    batches = ((1, requested, 2, 2, 0, error), (3, 3, 3, 3, 0, 0))
    generation = 2 if nack else 3
    events.expect(f"START boot={boot} normal={int(not nack)}")
    begin(events, boot, generation)
    events.expect("EMPTY error=0 {'first': '0', 'requested': '0', 'offered': '0', "
                  "'pending': '0', 'dropped': '0', 'running': '0', 'error': '0'}",
                  "HISTORY first=1 count=2 stored=2 gaps=0 first_gaps=[]")
    if nack:
        events.expect("Sensor error 264 after 2 of 4 readings. Stored 2, dropped 0, unproduced 2.")
        age, = events.match(r"RETAINED 2 264 (\d+)")
        previous = int(age)
    else:
        timing(events)
        previous = sample(events, boot, snapshots, 2, 0)
        events.expect("PASS")
    begin(events, boot, generation + 1)
    progress = dict(first="1", requested=str(requested), offered="2", pending="0",
                    dropped="0", running="0", error=str(error))
    age = sample(events, boot, snapshots, 2, error, f" {progress}")
    require(0 < previous < age, "Second batch refreshed ID 2")
    events.expect("HISTORY first=3 count=3 stored=3 gaps=0 first_gaps=[]")
    timing(events)
    sample(events, boot, snapshots, 5, 0)
    events.expect("PASS")
    rows = saved(events, batches, snapshots)
    events.expect("PASS same boot, two batches, five readings")
    events.finish()
    return rows, batches


def failed_transfer(events, command, elapsed):
    events.expect(f"NACK step=tx address=0x63 command={command} result=264 elapsed_us={elapsed}")


def driver_recovery(events, wake, stop):
    failed_transfer(events, "0x36f6", wake)
    events.match(r"W \(\d+\) scd4x: Wake up skipped during recovery: ESP_ERR_INVALID_RESPONSE")
    failed_transfer(events, "0x3f86", stop)
    events.match(r"E \(\d+\) scd4x: Failed to stop periodic measurement: ESP_ERR_INVALID_RESPONSE")


def publisher(text, digest, watch, nack):
    events = Events(text)
    events.expect(FLASH + digest, "BLE connected session=1", "BLE subscribe session=1 enabled=1")
    last = notify(events, 0)
    failure = r"W \(\d+\) scd4x: Write transfer failed: ESP_ERR_INVALID_RESPONSE\. Trying to recover\."
    if nack:
        events.expect("NACK step=probe address=0x63 result=261 elapsed_us=232",
                      "NACK step=redirect address=0x63 result=0 elapsed_us=44")
        failed_transfer(events, "0xe4b8", 527)
        events.match(failure)
    # Notification 2 was submitted during the driver's first recovery attempt.
    last = notify(events, last)
    if nack:
        driver_recovery(events, 597, 574)
        events.expect("NACK step=read address=0x63 result=264 elapsed_us=1058313",
                      "SAMPLER step=read error=264")
        failed_transfer(events, "0x3f86", 200)
        events.match(failure)
        driver_recovery(events, 586, 433)
        events.expect("NACK step=stop address=0x63 result=264 elapsed_us=1048979",
                      "NACK step=restore address=0x62 result=0 elapsed_us=51",
                      "SAMPLER step=stop error=264", "BLE sensor error=264")
        last = notify(events, last)
        events.expect("NACK step=tx address=0x62 command=0x3f86 result=0 elapsed_us=899",
                      "NACK step=retry address=0x62 result=0 elapsed_us=509128")
    for _ in range(3):
        last = notify(events, last)
    updates = 6 if nack else 5
    events.expect("BLE subscribe session=1 enabled=0",
                  f"BLE disconnected session=1 reason=531 updates={updates} reads=2 queued={updates} "
                  "skipped=0 superseded=0 failed=0 stack=3612",
                  f"BLE advertise name={watch} status=0")
    events.finish()


def check(files, run, database=None):
    boot, digest, _ = RUNS[run]
    nack = run == "Nack"
    watch = "a17c0001" if nack else boot[-8:]
    rows, batches = receiver(files["receiver"], boot, nack)
    interval = rows[3][-1] - rows[2][-1]
    require(interval == (8600 if nack else 6510), "Changed interval between IDs 2 and 3")
    publisher(files["sender"], digest, watch, nack)
    # The same Sense stayed up for both captures. STOPPED totals include earlier sessions.
    ages = subscriber(files["sense"], SENSE, boot, rows, watch=watch, attempt=33 if nack else 32,
                      faults=(264,) if nack else (), totals=(18, 21, 18) if nack else (17, 19, 12))
    observed, polls = display(files["panel"], PANEL, fault_ages=(3, 8) if nack else None)
    if nack:
        require(ages == [39, 29, 2129, 30, 29, 49, 12044, 12094], "BLE ages changed")
        require(observed == (43, [14, 15, 16, 17, 18], [], []), "Panel fault observations changed")
        require(polls[19] == ("LIVE", 3, 0) and polls[36] == ("STALE", 5, 12),
                "Unexpected panel recovery or expiry")
    else:
        require(ages == [29, 19, 19, 19, 28, 12023, 12088], "BLE ages changed")
        require(observed == (43, [], [], [23]), "Panel baseline changed")
        require(polls[17] == ("LIVE", 3, 0) and polls[34] == ("STALE", 5, 12),
                "Unexpected panel transition or expiry")
    if database is not None:
        history(boot, rows, None, database, batches)
    return interval, observed[1], ages[-2:]


def verify(files, run, database=None):
    result = check(files, run, database)
    require(fingerprint(files) == RUNS[run][2], "Archived transcript changed")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=RUNS, help="otherwise check both archived trials")
    parser.add_argument("--db", type=Path, help="also check the original Pi SQLite file read-only")
    args = parser.parse_args()
    if args.db and not args.run:
        parser.error("Select the captured --run when supplying --db")
    for run in [args.run] if args.run else RUNS:
        interval, polls, ages = verify(load(HERE / run, page=False), run, args.db)
        print(f"{run} passed. 5 saved, ID 2 to 3 in {interval} ms. "
              f"Panel SENSOR polls {polls}. BLE stale and resync ages {ages} ms.")
