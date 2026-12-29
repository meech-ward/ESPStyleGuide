"""Build the standalone delivery comparison from reconciled readings."""
import json
from pathlib import Path


def render(rows: list[dict]) -> str:
    """Include only public fields for a continuous sequence from one boot."""
    if not rows:
        raise ValueError("Expected at least one reference reading")
    readings = []
    integers = ("seq", "ppm", "temp_mc", "rh_milli")
    required = (*integers, "stored", "display", "ble", "stage")
    for seq, row in enumerate(rows, 1):
        if (not all(key in row for key in required)
                or any(type(row[key]) is not int for key in integers) or row["seq"] != seq
                or type(row["stored"]) is not bool or type(row["display"]) is not bool
                or row["ble"] not in (None, "read", "notify")
                or not isinstance(row["stage"], str) or not row["stage"].strip()):
            raise ValueError(f"Invalid reference reading at sequence {seq}")
        reading = {key: row[key] for key in required}
        for channel in ("ble", "display"):
            key = channel + "_stale"
            stale = row.get(key, False)
            if type(stale) is not bool or (stale and not row[channel]):
                raise ValueError(f"Invalid {key} at sequence {seq}")
            reading[key] = stale
        readings.append(reading)

    # The JSON lives in a text-only script element. Never emit a literal end tag.
    data = json.dumps(readings, separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).with_name("delivery.html.in").read_text(encoding="utf-8")
    return template.replace("__READINGS__", data)
