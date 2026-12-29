"""On the Pi, compare the NACK experiment with the ordinary SCD40 sender."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys

WIFI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WIFI))
from exercise import Client, Progress, fields, latest, require


def run(host, path, normal):
    require(not path.exists(), "Use a fresh database")
    with Client(host) as client:
        info = client.status("INFO")
        boot = info["boot"]
        require(info["source"] == "scd4x" and
                not Progress.parse(client.status("PROGRESS")).requested, "Start on a fresh sender")
    print(f"START boot={boot} normal={int(normal)}")

    def record(count, failed=False):
        result = subprocess.run([sys.executable, "-Bu", str(WIFI / "exercise.py"), host,
                                 "--expected-boot", boot, "--db", str(path), "--acquire", str(count)],
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=80)
        print(result.stdout, end="")
        require(result.returncode == int(failed), result.returncode)
        require("Sensor error " in result.stdout if failed else "PASS" in result.stdout,
                "Unexpected receiver outcome")

    if not normal:
        record(4, failed=True)
        previous = fields(latest(host), "SAMPLE")
        require(previous["boot"] == boot and previous["seq"] == "2" and
                int(previous["error"]) != 0, previous)
        print("RETAINED", previous["seq"], previous["error"], previous["age_ms"])
    else:
        record(2)
    record(3)
    with closing(sqlite3.connect(path)) as db:
        batches = db.execute("""SELECT first_seq,requested,stored,offered,dropped,error
                                FROM attempts WHERE boot=? ORDER BY id""", (boot,)).fetchall()
        error = 0 if normal else int(previous["error"])
        require(batches == [(1, 2 if normal else 4, 2, 2, 0, error), (3, 3, 3, 3, 0, 0)], batches)
        for batch in batches:
            print("ATTEMPT", *batch)
        values = db.execute("""SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples
                               WHERE boot=? ORDER BY seq""", (boot,)).fetchall()
        require([v[0] for v in values] == [1, 2, 3, 4, 5], values)
        for sample in values:
            print("SAVED", *sample)
    print("PASS same boot, two batches, five readings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--normal", action="store_true")
    args = parser.parse_args()
    run(args.host, args.db, args.normal)
