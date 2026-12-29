"""Cross-check ACKs, full S3 hold, HTTP samples, GPIO and both timing windows."""
from hashlib import sha256
import json
from math import ceil
from statistics import median

from replay import RESULTS, S3_ELF, Trial, measurements, require

STOCK = "e7e612372bd7fea7616e23774b867100e22d6ffe23c249fc8f61f1338a346877"
FAST = "3decbdd33b03fac9bacb1af09e4f200226165b5b310146f2d294a1def9617a3a"


CAPTURES = [
    ("pressure-stock.txt", STOCK, "5351356a", "613d2e0f1e5e731af92c42ae4dccbd6ba6db056eae22f1167bd157c26900ad1f"),
    ("pressure-fast.txt", FAST, "22655a4b", "f2f8e5e0177b6d17da8cb749b4c3e84dd62b97b2c787d271d04a7576bb6fe0a5"),
]


def verify(text, elf, boot):
    head, sense, events = text.split("\n", 2)
    require(head == "# C6 FLASH verified elf=" + elf and
            sense == "# S3 FLASH verified elf=" + S3_ELF, "wrong image")
    trial = Trial(events, boot, "pressure")
    if trial.c6[0].startswith("W "):
        trial.ba_add()
    trial.connect()
    trial.status("web", 1)
    trial.state("START", "web", 1)
    trial.link("HOLD")
    trial.s3_hold()
    pi = trial.pi
    while pi[0].startswith("POLL ") and '"owner":"web"' in pi[0]:
        trial.state("POLL", "web", 1)
    while pi[0].startswith("POLL ") and '"current":0' in pi[0]:
        trial.state("POLL", "ble", 1)
    trial.state("POLL", "ble", 1, 60)
    # Each reported refusal corresponds to one counted application reply.
    times, issued = [], []
    samples = 0
    while pi[0].startswith(("REFUSED ", "SAMPLE ")):
        if pi[0].startswith("SAMPLE "):
            trial.state("SAMPLE", "ble", 1, 60)
            samples += 1
        else:
            n, start, elapsed = pi.numbers(r"REFUSED (\d+) (\d+) (\d+)")
            require(n == len(times) + 1 and start < 24_010_000 and elapsed > 0, "request")
            if issued:
                require(start >= issued[-1] + max(times[-1], 50_000) - 2, "overlap")
            issued.append(start)
            times.append(elapsed)
            trial.replies += 1
    duration, = pi.numbers(r"DURATION_US (\d+)")
    require(samples and times and 24_000_000 <= duration and
            duration >= issued[-1] + times[-1], "workload")
    while pi[0].startswith("DRAIN ") and '"owner":"ble"' in pi[0]:
        trial.state("DRAIN", "ble", 1, 0 if '"percent":0,' in pi[0] else 60)
        trial.command("1 0 STALE")
    trial.state("DRAIN", "idle", 0, drops=1)
    trial.c6.expect("LIGHT BLE left session=1")
    pi.expect("USB S3 WAIT")
    row = pi.take()
    require(row.startswith("WINDOW "), "missing timing window")
    window = json.loads(row[7:])
    require(set(window) == {"tick_gap_us", "ble_gap_us", "last_on_us", "longest_on_us", "edges",
                            "expired_on", "expired_zero", "web_cutoffs", "ble_writes", "lit_tick_us",
                            "gap_at"} and all(type(x) is int for x in window.values()), "schema")
    require(window["ble_writes"] == 301 and window["edges"] == 2 and
            window["expired_on"] == window["expired_zero"] == window["web_cutoffs"] == 0 and
            window["longest_on_us"] == window["last_on_us"] >= 29_000_000 and
            0 < window["lit_tick_us"] <= window["tick_gap_us"] and
            0 < window["ble_gap_us"] < 250_000 and 2 <= window["gap_at"] <= 301, "timing")
    trial.command("1 0 STALE")
    trial.end()
    trial.connect()
    trial.status("web", 2)
    trial.command("1 0 APPLIED")
    trial.state("RETURN", "web", 2, 0, drops=1)
    trial.end()
    trial.finish("pressure")
    values = measurements(trial)
    times.sort()
    return dict(samples=samples, replies=len(times), median_us=median(times),
                p95_us=times[ceil(len(times) * .95) - 1], max_us=times[-1],
                hold=values["hold"], c6=values["c6"], window=window)


if __name__ == "__main__":
    for name, elf, boot, digest in CAPTURES:
        content = (RESULTS / name).read_bytes()
        observed = verify(content.decode("ascii"), elf, boot)
        require(sha256(content).hexdigest() == digest, "changed archive")
        print(name, observed)
