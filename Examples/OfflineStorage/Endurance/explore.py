"""Replay the endurance evidence and check the offline page.

Place trial.zip, expected.json and trends.json together in this script's results
directory. Run python3 -B explore.py --refresh to generate explore.html and
open it directly in a browser. Omit --refresh to check the saved page.
"""
import argparse
import csv
import json
from pathlib import Path
from zipfile import BadZipFile

import trends
import trial
from Delivery import packet
from report import STORE, require

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
PAGE = HERE / "explore.html"


def trace(lines, event):
    """Record logged depths from the triggering empty release to the first empty release after rejoin."""
    points = []
    lease = None
    for line in lines:
        if line == "WIFI lease" and points and lease is None:
            lease = len(points) - 1
        if operation := STORE.fullmatch(line):
            released = operation[1] == "released"
            seq, depth = int(operation[3]), int(operation[4])
            if not points and released and seq == event["after_seq"]:
                points.append(depth)
            elif points:
                points.append(depth)
                if released and seq == event["first_empty_release"]:
                    changes = 2 * (seq - event["after_seq"])
                    require(not points[0] and not depth and lease is not None and len(points) == changes + 1,
                            "incomplete queue history")
                    return points, lease
    raise ValueError("missing final release")


def plot(points, lease, width, height):
    # Share both axes between holds. A vertical marker separates the changes
    # logged before and after the lease. No clock interpolation is involved.
    def area(start, stop, color):
        samples = " ".join(f"{i},{height - points[i]}" for i in range(start, stop + 1))
        return f'<polygon fill="{color}" points="{start},{height} {samples} {stop},{height}"/>'

    return f"""<div class="plot" aria-hidden="true">
<div class="axis"><span>{height}</span><span>0</span></div>
<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none">
{area(0, lease, '#325aa9')}
{area(lease, len(points) - 1, '#007966')}
<path d="M{lease},0V{height}" stroke="currentColor" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>
</svg>
<div class="ticks"><span>0</span>Flash operations<span>{width}</span></div></div>"""


def bounds(interval):
    # Round outwards so the conversion-based interval stays conservative.
    lo, hi = interval
    return f"{lo // 1000}–{(hi + 999) // 1000} s"


def hold(hour, event, panel, ble, series, axes):
    points, lease = series
    return f"""<article>
<h3>Hour {hour} <span>Peak of {max(points)} pending</span></h3>
{plot(points, lease, *axes)}
<dl>
<dt>Loss to lease</dt><dd>{bounds(event['disconnect_to_lease_ms'])}</dd>
<dt>Offline conversions</dt><dd>{event['offline_conversions']}</dd>
<dt>Pending at lease</dt><dd>{points[lease]}</dd>
<dt>Lease to empty</dt><dd>{bounds(event['lease_to_empty_ms'])}</dd>
<dt>Operations to empty¹</dt><dd>{len(points) - 1}</dd>
<dt>BLE reads in outage</dt><dd>{ble['n']}</dd>
<dt>Median BLE round trip</dt><dd>{ble['median'] / 1000:,.1f} ms</dd>
</dl>
<p>The panel showed <b>#{panel['retained_seq']:,}</b> at an age of {panel['oldest_retained_s']} s
and resumed at <b>#{panel['resumed_seq']:,}</b>. Reading <b>#{event['first_empty_release']:,}</b>
was the first release to leave the queue empty after the lease.</p>
</article>"""


def number(value):
    return int(value) if value == int(value) else value


def hour_column(hour, event, live, ble, unmatched):
    free = hour["free_bytes"]
    median = f"{number(free['median']):,} B" if free else "No sample"
    return f"""<div><h3>Hour {hour['hour']}</h3>
<dl>
<dt>Loss to lease</dt><dd>{bounds(event['disconnect_to_lease_ms'])}</dd>
<dt>Lease to empty</dt><dd>{bounds(event['lease_to_empty_ms'])}</dd>
<dt>Offline conversions</dt><dd>{event['offline_conversions']}</dd>
<dt>Distinct live readings</dt><dd>{live:,}</dd>
<dt>BLE reads</dt><dd>{ble:,}</dd>
</dl>
<dl>
<dt>Expected heap polls</dt><dd>{hour['expected']}</dd>
<dt>Missing replies</dt><dd>{hour['missing']}</dd>
<dt>Crossed an event</dt><dd>{hour['crossed']}</dd>
<dt>Through recovery</dt><dd>{hour['through_recovery']}</dd>
<dt>Eligible / unmatched</dt><dd>{free['n'] if free else 0} / {unmatched}</dd>
<dt>Median eligible free</dt><dd>{median}</dd>
<dt>Internal low at hour end</dt><dd>{hour['last_internal_minimum_bytes']:,} B</dd>
</dl></div>"""


def comparison(pair, columns, scale):
    left, right = pair["hours"]
    change = pair["change_bytes"]
    if change:
        median = change["median"]
        side = "decrease" if median < 0 else "increase"
        bar = f'<i class="{side}" style="width:{abs(median) * 50 / scale:.3f}%"></i>'
        delta = f"{number(median):+,} B" if median else "0 B"
        detail = (f"Later free heap was lower in {pair['lower']} of {change['n']} matched minutes. "
                  f"Individual changes ranged from {change['min']:+,} to {change['max']:+,} bytes.")
    else:
        bar, delta, detail = "", "No match", "These hours had no shared eligible minutes."
    return f"""<details><summary>
<b>Hours {left} &amp; {right}</b>
<span>{change['n'] if change else 0} matched</span>
<span class="track" aria-hidden="true">{bar}</span>
<b>{delta}</b></summary>
<p>{detail}</p><div class="columns">{columns}</div></details>"""


def render(folder, results):
    # All visible data are numbers from one verified snapshot. Keep boot IDs,
    # sensor values, file paths and console text out of the page.
    run = trial.verify(folder)
    monitor, panel, ble = run["monitor"], run["display"], run["ble"]
    lines = (folder / "01.txt").read_text().splitlines()
    heap = trends.summarize(lines, monitor)
    for name, actual in [("expected.json", run), ("trends.json", heap)]:
        expected = json.loads((results / name).read_text())
        require(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True),
                f"trial disagrees with {name}")

    events = monitor["outages"]
    planned = [(event, timing) for event, timing in zip(events, ble["during_wifi_loss_us"])
               if event["deliberate"]]
    holds = [0, 6]
    traces = [trace(lines, planned[i][0]) for i in holds]
    axes = max(len(points) - 1 for points, _ in traces), max(max(points) for points, _ in traces)
    plots = "".join(hold(i + 1, planned[i][0], view, planned[i][1], series, axes)
                    for i, view, series in zip(holds, panel["holds"], traces))

    def column(hour, unmatched):
        i = hour - 1
        return hour_column(heap["hours"][i], planned[i][0], panel["distinct_live_by_hour"][i],
                           ble["successes_by_hour"][i], unmatched)

    scale = max([1] + [abs(p["change_bytes"]["median"]) for p in heap["pairs"] if p["change_bytes"]])
    comparisons = []
    for pair in heap["pairs"]:
        a, b = pair["hours"]
        columns = column(a, pair["earlier_only"]) + column(b, pair["later_only"])
        comparisons.append(comparison(pair, columns, scale))

    delivery = monitor["delivery"]
    receiver = delivery["receiver"]
    skipped = ", ".join(f"{lo}–{hi}" if lo != hi else str(lo)
                        for lo, hi in panel["missing_live_ranges"])
    interior = panel["between_outages"]
    poll_counts = interior["first_view_by_state"]
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>What keeps working offline? · ESP handbook</title>
<style>
{(HERE / 'explore.css').read_text(encoding='utf-8')}</style>
<main>
<header><span>ESP handbook · Offline storage</span><span>12 hours · 3 boards</span></header>
<h1>What keeps working offline?</h1>
<p>The test asked the sensor C6 to disconnect from Wi-Fi once an hour. See how the flash queue,
round display and BLE reader responded. Compare the two ten-minute holds, then inspect all twelve recoveries.</p>
<div class="stats">
<div><b>{receiver['stored']:,}</b>Unique Pi records</div>
<div><b>{delivery['released']:,}</b>Flash releases</div>
<div><b>{delivery['max_depth']:,} / {delivery['boots'][0]['capacity']:,}</b>Peak queue / capacity</div>
<div><b>{monitor['gap_ms']['max'] / 1000:.3f} s</b>Longest sensor gap</div>
</div>
<section>
<h2>Pending readings through recovery</h2>
<div class="legend"><span>Before lease</span><span>After lease</span></div>
<div class="columns">{plots}</div>
<p class="note">¹ From the last empty release before disconnect, count each save or release as one
operation. Both charts use the same axes. The dashed line marks lease renewal in USB order.
Time ranges use adjacent sensor timestamps rounded out to whole seconds.
BLE counts and round trips here include successful reads entirely inside each outage.</p>
<p>Use the latest reading for the panel and release queued readings in order after confirmation.
Compare sequence numbers across devices. The logs cannot place a redraw and a release on a common clock.
A BLE reply can match several identical readings within its USB window.</p>
</section>
<section>
<h2>Which readings did the display skip?</h2>
<p><b>{panel['distinct_live']:,} of {delivery['readings']:,}</b> stored readings appeared live.
Sequences without a live view include <b>{skipped or 'none'}</b>.</p>
<p>Between scheduled interruptions, {poll_counts.get('OFFLINE', 0):,} of {sum(poll_counts.values()):,}
polls in the measured windows first showed offline. The longest run was
{interior['longest_consecutive_offline_polls']} polls. A failed poll alone cannot establish a Wi-Fi disconnect.</p>
</section>
<section>
<h2>Did free heap change six hours later?</h2>
<p>Match the same minute of each hour after recovery. For every match, subtract earlier free bytes from
later free bytes. The bars show the median change with zero in the middle. Open a pair to see excluded polls.</p>
<div class="pairs">{''.join(comparisons)}</div>
<p class="note">A poll counts as crossed if a conversion, storage change, disconnect or lease intervened.
Through recovery counts other replies up to the first empty release after the planned outage.
Eligible polls include unmatched minutes. The internal low tracks the boot minimum for internal byte-addressable memory.
The station reports current free heap. Avoid subtracting the two.
A decline alone cannot establish a leak.</p>
<p class="note">Each hour counts distinct live panel sequences. BLE counts successful reads by
the conversion before each request. Only scheduled outages contribute timing ranges here.
Additional disconnects in this run · {len(events) - len(planned)}.</p>
</section>
<footer>One boot · Upload attempts {delivery['sends']:,} · Recognized repeats {receiver['effects']['repeat']:,} ·
Failed BLE reads {ble['failed']:,}. The first reply was deliberately withheld after commit.
A successful replay checks the recorded observations. Power failures and flash lifetime remain open.</footer>
</main></html>
"""


def page(results):
    return packet.replay(results / "trial.zip", trial.FILES, lambda folder: render(folder, results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="write explore.html after validation")
    args = parser.parse_args()
    try:
        output = page(RESULTS)
        if args.refresh:
            PAGE.write_text(output, encoding="utf-8")
        else:
            require(PAGE.read_text(encoding="utf-8") == output, "rebuild explore.html with --refresh")
        print("Verified the endurance page against the trial and heap comparisons.")
    except (BadZipFile, OSError, ValueError, csv.Error) as error:
        raise SystemExit(f"Cannot verify endurance page. {error}")
