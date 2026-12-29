"""Render the checked delivery logs as one portable HTML document."""
import argparse
from collections import Counter, defaultdict
from html import escape

import replay

PAGE = replay.RESULTS / "delivery.html"
CASES = {
    "Retry": ("The Pi stored a reading before the timeout",
              "A 503 came before storage. A timeout came after it. Retrying the same ID let the service "
              "recognize the duplicate. The C6 rejected a separate oversized reply after the service had saved the value."),
    "Cancel": ("The destination changed during a request",
               "Clearing SOURCE made the pending result stale. The service had already saved the reading. "
               "The C6 skipped the next upload while SOURCE was empty and resumed when it was set again."),
    "Stall": ("The upload queue filled",
              "A deliberate pause held one request in the worker. Two more readings filled its queue. "
              "The next reading still reached SQLite while the uploader dropped its newest offer."),
    "Slow": ("The recorder fell behind",
             "The recorder saved the first row but withheld its acknowledgment. Its queue filled. "
             "After reconnecting, it recognized the repeated row. HTTPS had accepted even the readings missing from SQLite."),
}
PATHS = {"capture": "C6 + recorder", "peer": "HTTPS", "history": "SQLite", "sense": "BLE", "panel": "Display"}
COLUMNS = ["SQLite", "HTTPS service", "C6 result", "BLE age", "Live polls"]


def readings(mode):
    files = replay.load(mode)
    replay.check(mode, files)

    def events(file, name):
        for line in files[file].splitlines():
            if file == "capture":
                line = line.partition(" ")[2]  # Discard the relay timestamp.
            if line.startswith(name + " "):
                yield dict(word.split("=", 1) for word in line.split() if "=" in word)

    batch, = events("history", "BATCH")
    saved = {e["seq"] for e in events("history", "ROW")}
    held = {e["seq"] for e in events("capture", "PI COMMITTED") if e["ack"] == "WITHHELD"}
    polls = Counter(e["seq"] for e in events("panel", "DISPLAY state=LIVE"))
    ble = {e["seq"]: e for e in events("sense", "AIR") if e["state"] == "LIVE"}
    service, client = defaultdict(list), defaultdict(list)
    for put in events("peer", "PUT"):
        effect = {"new": "Stored", "busy": put["status"], "repeat": "Duplicate"}[put["effect"]]
        service[put["seq"]].append(effect)
    for attempt in events("capture", "C6 HTTPS"):
        result = {"ack": "ACK", "busy": "Busy", "timeout": "Timeout", "size": f"Rejected {attempt.get('length')} B",
                  "stale": "Stale"}[attempt.get("result", "stale")]
        client[attempt["seq"]].append(result)

    final = list(events("capture", "PI UPLOAD"))[-1]
    absent = [label for key, label in (("full", "Queue full"), ("skipped", "Skipped")) if int(final[key])]
    for n in range(int(batch["first"]), int(batch["first"]) + int(batch["offered"])):
        seq = str(n)
        sqlite = "Saved once" if seq in held else "Saved" if seq in saved else "Missing"
        stored = "Stored" in service[seq]
        confirmed = client[seq][-1:] == ["ACK"]
        if not client[seq]:
            reason, = absent  # Only attribute a missing request when the trace has a single cause.
            client[seq].append(reason)
        labels = [sqlite, " → ".join(service[seq]) or "No request", " → ".join(client[seq]),
                  ble[seq]["age_ms"] + " ms", str(polls[seq])]
        ack = None if stored and not confirmed else confirmed
        marks = [seq in saved, stored, ack, seq in ble, polls[seq] > 0]
        yield n, ble[seq]["ppm"], labels, marks


def overview(cases):
    all_rows = [row for rows in cases.values() for row in rows]
    counts = [sum(row[3][i] is True for row in all_rows) for i in range(len(COLUMNS))]
    both = sum(all(row[3][:2]) for row in all_rows)
    text = (f'Of <strong>{len(all_rows)} readings</strong>, SQLite saved {counts[0]} and the HTTPS service stored '
            f'{counts[1]}. Only <strong>{both}</strong> reached both.')
    links = "".join(f'<th><a href="#{name}">{name}</a></th>' for name in cases)
    rows = ""
    for i, name in enumerate(["SQLite", "HTTPS store", "C6 ACK", "BLE", "Display"]):
        rows += f'<tr><th scope="row">{name}</th>'
        for mode, group in cases.items():
            marks = "".join(f'<i class="{tone(states[i])}" title="{mode} #{n} · {escape(values[i])}"></i>'
                            for n, _, values, states in group)
            rows += f'<td><div>{marks}</div></td>'
        rows += f'<td>{counts[i]} / {len(all_rows)}</td></tr>'
    return f'''<p class="lead">{text}</p>
<section class="overview" aria-label="Delivery by reading">
<table><thead><tr><th>Observation</th>{links}<th>Total</th></tr></thead><tbody>{rows}</tbody></table>
<div class="key"><span><i></i>Observed</span><span><i class="warn"></i>Stored without a valid ACK</span>
<span><i class="miss"></i>Absent</span></div>
</section>'''


def tone(value):
    return "warn" if value is None else "ok" if value else "miss"


def detail(mode, rows):
    title, description = CASES[mode]
    links = "".join(f'<a href="{mode}/{key}.txt">{label}</a>' for key, label in PATHS.items())
    headings = "".join(f"<th>{label}</th>" for label in COLUMNS)
    body = ""
    for n, ppm, labels, marks in rows:
        cells = "".join(f'<td class="{tone(mark)}" data-label="{key}">{escape(label)}</td>'
                        for label, mark, key in zip(labels, marks, COLUMNS))
        body += f'<tr><th scope="row"><b>#{n}</b> {ppm} ppm</th>{cells}</tr>\n'
    return f'''<section id="{mode}"><div class="bar"><span>{mode}</span><a href="#top">Summary ↑</a></div>
<h2>{title}</h2><p>{description}</p>
<table aria-label="{mode} readings"><thead><tr><th>ID &amp; CO₂</th>{headings}</tr></thead><tbody>{body}</tbody></table>
<footer>Logs {links}</footer></section>'''


STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f2f5f1;color:#143633;font:16px/1.52 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:1010px;margin:auto;padding:42px 26px 64px}
a{color:#00695c;text-decoration-thickness:1px;text-underline-offset:.2em}
a:hover,a:focus{color:#9e3f14}
h1,h2{font-family:Georgia,serif;letter-spacing:-.032em;line-height:1.09;font-weight:500;text-wrap:balance}
h1{font-size:clamp(40px,6vw,66px);margin:26px 0 16px}
h2{font-size:clamp(28px,4.3vw,38px);margin:13px 0}
p{margin:0 0 22px;max-width:81ch;color:#405754}
.lead{font-size:clamp(18px,2vw,22px);max-width:70ch}
strong{color:#103d37}
.bar,footer,.key,.key span{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.bar{justify-content:space-between;gap:6px;font-size:13px}
.bar span{font:700 13px ui-monospace,monospace;text-transform:uppercase;color:#00695c;letter-spacing:.11em}
header{border-bottom:1px solid #bdcec8;padding-bottom:17px}
section{background:white;border:1px solid #d6e1dc;border-radius:13px;margin:22px 0 0;padding:25px 30px;scroll-margin:12px}
table{border-collapse:collapse;width:100%;font:15px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:11px 9px}
thead th{font-weight:500;font-size:13px;color:#536b67;padding-top:0}
tbody tr{border-top:1px solid #e0e8e4}
tbody th{font-weight:500}
b{font:600 14px ui-monospace,monospace;display:inline-block;min-width:2.5em;color:#58716d}
td.ok{color:#126459}
td.warn{background:#fff0cd;color:#7c4300;font-weight:600}
td.miss{background:#f7e8e4;color:#883d29;font-weight:600}
footer,.key{border-top:1px solid #dbe5e0;padding-top:16px;color:#546966;font-size:14px}
footer{margin-top:4px}
.overview{padding:22px 24px}
.overview tr{border:0}
.overview th,.overview td{padding:5px 9px;white-space:nowrap}
.overview th:first-child,.overview th:last-child{width:1%}
.overview th:last-child,.overview td:last-child{text-align:right}
.overview td div{display:flex;gap:3px}
i{display:inline-block;width:16px;height:15px;flex:auto;border-radius:3px;background:#168576}
i.warn{background:repeating-linear-gradient(135deg,#a05900 0 3px,#ffe2a1 3px 6px)}
i.miss{border:1.5px dashed #974e39;background:#fff4ef}
.key{margin:15px 9px 0}
.key span{gap:7px}
.note{margin:18px 2px 28px;max-width:none;font-size:14px}
@media(max-width:760px){
 main{padding:21px 12px}section,.overview{padding:16px 12px}
 .overview th,.overview td{padding:5px 3px;font-size:12px}.overview td div{gap:2px}.overview td i{width:6px}
 th,td{padding:10px 5px;font-size:14px}.key,footer{font-size:13px;gap:8px 14px}
}
@media(max-width:610px){
 .overview{overflow:auto}.overview td i{width:3px;border-radius:1px}.overview td div{gap:1px}
 .overview th,.overview td{font-size:11px;padding:5px 2px}
 section[id] thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}
 section[id] table,section[id] tbody{display:block}
 section[id] tbody tr{display:grid;grid-template-columns:1fr 1fr 1fr;align-items:stretch;padding:6px 0}
 section[id] td,section[id] th{padding:6px;font-size:13px}
 td[data-label]::before,section[id] b{display:block;font-size:11px;color:#526962;margin-bottom:2px;content:attr(data-label)}
}
@media print{main{padding:0}body{background:white}section{break-inside:avoid}i,td{print-color-adjust:exact}}
"""


def render():
    replay.verify_archive()
    if CASES.keys() != replay.RUNS.keys():
        raise ValueError("Delivery page cases differ from replay inventory")
    cases = {mode: list(readings(mode)) for mode in CASES}
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Where each reading went · ESP-IDF bench</title><style>{STYLE}</style></head>
<body><main id="top">
<header class="bar"><span>ESP-IDF bench · SCD40</span><a href="SHA256SUMS">Capture checksums</a></header>
<h1>Where each reading went</h1>
{overview(cases)}
<p class="note">Each mark follows one CO₂ reading. IDs restart with each trial. A Pi recorded WebSocket
history in SQLite and held HTTPS uploads in memory. ACK means the sending C6 verified the reply.
BLE age comes from the notification. Live polls count HTTP display logs for that ID, without checking pixels.</p>
{''.join(detail(name, rows) for name, rows in cases.items())}
</main></body></html>
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the checked-in page needs regeneration")
    args = parser.parse_args()
    output = render().encode("utf-8")
    if args.check:
        if not PAGE.is_file() or PAGE.read_bytes() != output:
            raise SystemExit("Stale delivery page. Run python3 -B report.py")
        print("Delivery page matches the verified captures.")
    else:
        PAGE.write_bytes(output)
