"""On the Pi, run the reviewed receiver against a freshly booted coexist-faults build."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic, sleep

WIFI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WIFI))
from exercise import Client, Progress, commit, fields, latest, prepare, require, start


def run(host, path):
    require(not path.exists(), "Choose a fresh database for this trial")
    with Client(host) as client:
        info = client.status("INFO")
        boot = info["boot"]
        require(info["source"] == "scd4x", info)
        before = Progress.parse(client.status("PROGRESS"))
        require(not before.requested, "Reset and provision the test image first")
        prepare(path)
        attempt, _ = start(client, path, boot, before, 4)
        print(f"START boot={boot} requested=4")
        deadline = monotonic() + 18
        while monotonic() < deadline:
            row = client.ask("READ")
            if row != "EMPTY":
                item = fields(row, "ITEM")
                require(item["seq"] == "1" and commit(path, boot, item, attempt) == "inserted", item)
                print("COMMIT seq=1 disconnect_before_ack")
                break
            sleep(.2)
        else:
            raise TimeoutError("No real reading")
    with Client(host) as client:
        deadline = monotonic() + 25
        while monotonic() < deadline:
            progress = Progress.parse(client.status("PROGRESS"))
            if not progress.running:
                break
            sleep(.25)
        require(progress == Progress(1, 4, 2, 2, 0, 0, 263), progress)
        print("FAILED", progress)
        client.expect("START 1", "REFUSED")
        print("BLOCKED until drained")

    def command(*mode, error=False):
        result = subprocess.run([sys.executable, "-B", str(WIFI / "exercise.py"), host,
                                 "--expected-boot", boot, "--db", str(path), *mode],
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        print(result.stdout, end="")
        require(result.returncode == int(error), result.returncode)
        require("Sensor error 263" in result.stdout if error else "PASS" in result.stdout,
                "Receiver did not report the expected outcome")

    command("--resume", error=True)
    for count in ("2", "3"):
        report = fields(latest(host), "SAMPLE")
        require(report["seq"] == "2" and report["error"] == "263", report)
        print("RETAINED", report["seq"], report["error"], report["age_ms"])
        command("--acquire", count, error=count == "2")
    with closing(sqlite3.connect(path)) as db:
        batches = db.execute("""SELECT first_seq,requested,stored,offered,dropped,error
                                FROM attempts WHERE boot=? ORDER BY id""", (boot,)).fetchall()
        require(batches == [(1,4,2,2,0,263), (3,2,0,0,0,263), (3,3,3,3,0,0)], batches)
        for batch in batches:
            print("ATTEMPT", *batch)
        values = db.execute("""SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples
                               WHERE boot=? ORDER BY seq""", (boot,)).fetchall()
        require([v[0] for v in values] == [1,2,3,4,5], values)
        for sample in values:
            print("SAVED", *sample)
    print("PASS same boot, two failures, five readings, four unproduced")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    run(args.host, args.db)
