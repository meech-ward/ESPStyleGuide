"""Compare USB measurements with the actual text rendered in both Chromium contexts."""
from decimal import Decimal, ROUND_HALF_UP
import json
import re

from report import SAMPLE, require


def tenths(milli):
    # Match (milli / 1000).toFixed(1), including the direction of binary
    # rounding when a reading lies exactly between two decimal tenths.
    number = Decimal.from_float(milli / 1000)
    return str(number.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def compare_views(monitor, boot, lines):
    values = {}
    revision = 1
    for line in monitor:
        if row := SAMPLE.fullmatch(line):
            revision = max(revision, int(row[6]))
            values[int(row[1])] = row[3], tenths(int(row[4])), tenths(int(row[5]))

    seen = {1250: [], 390: []}
    interrupted = {1250: 0, 390: 0}
    revisions = {1250: 1, 390: 1}
    for line in lines:
        view = json.loads(line)
        width = view["width"]
        require(width in seen and view["boot"] == boot, "wrong view or boot")
        # An edit can advance the revision between conversions.
        current = int(view["revision"])
        require(revisions[width] <= current <= revision, "unexpected revision")
        revisions[width] = current
        label = re.fullmatch(r"(Sample|Last reading) #([1-9]\d*)", view["reading"])
        require(label and view["status"] in ("Connected", "Reconnecting", "Refreshing"),
                "missing observation or unexpected status")
        seq = int(label[2])
        require(seq in values and (view["ppm"], view["temperature"], view["humidity"]) == values[seq],
                f"rendered values differ at {seq}")
        ids = seen[width]
        require(not ids or seq >= ids[-1], f"displayed sequence regressed at {seq}")
        if view["status"] == "Connected":
            require(label[1] == "Sample", "connected view is historical")
            if not ids or ids[-1] != seq:
                ids.append(seq)
        else:
            require(label[1] == "Last reading" and ids and ids[-1] == seq, "unexpected retained value")
            interrupted[width] += 1

    result = {}
    for width, ids in seen.items():
        require(len(ids) >= 2, f"too few readings at width {width}")
        result[str(width)] = dict(first=ids[0], last=ids[-1], distinct=len(ids),
                                  missed=sorted(set(range(ids[0], ids[-1] + 1)) - set(ids)),
                                  disconnected_rows=interrupted[width])
    result["both"] = len(set(seen[1250]) & set(seen[390]))
    return result
