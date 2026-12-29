"""Integrate one complete load-only power trace, using receiver-confirmed effects."""
import argparse
import csv
import json
import math
from pathlib import Path
import re


HEADER = ["time_us", "voltage_v", "current_ma"]


def integrate(lines, *, max_gap_us, confirmed_effects):
    if type(max_gap_us) is not int or max_gap_us <= 0:
        raise ValueError("max gap must be a positive integer in microseconds")
    if type(confirmed_effects) is not int or confirmed_effects < 0:
        raise ValueError("confirmed effects must be a nonnegative integer")

    rows = csv.reader(lines, strict=True)
    if next(rows, None) != HEADER:
        raise ValueError("expected header " + ",".join(HEADER))

    start = previous = None
    count = largest_gap = 0
    peak_ma = energy_mj = 0.0
    for row in rows:
        where = f"line {rows.line_num}"
        if len(row) != 3 or not re.fullmatch("[0-9]+", row[0]):
            raise ValueError(f"{where} needs three fields and a nonnegative integer time_us")
        try:
            now = int(row[0])
            volts, ma = float(row[1]), float(row[2])
        except ValueError as error:
            raise ValueError(f"{where} contains a missing or invalid number") from error
        if not math.isfinite(volts) or volts <= 0:
            raise ValueError(f"{where} needs a finite, positive voltage")
        if not math.isfinite(ma) or ma < 0:
            raise ValueError(f"{where} needs a finite, nonnegative load current")
        power_mw = volts * ma
        if not math.isfinite(power_mw):
            raise ValueError(f"{where} power exceeds numeric range")

        if previous is None:
            start = now
        else:
            gap = now - previous
            if gap <= 0:
                raise ValueError(f"{where} timestamps must strictly increase")
            if gap > max_gap_us:
                raise ValueError(f"{where} gap of {gap} us exceeds {max_gap_us} us")
            largest_gap = max(largest_gap, gap)
            # Average the two instantaneous powers. A milliwatt-second is a millijoule.
            energy_mj += (prior_mw / 2 + power_mw / 2) * (gap / 1_000_000)
            if not math.isfinite(energy_mj):
                raise ValueError(f"{where} energy exceeds numeric range")

        peak_ma = max(peak_ma, ma)
        previous, prior_mw = now, power_mw
        count += 1

    if count < 2:
        raise ValueError("need at least two samples")
    return {
        "samples": count,
        "duration_us": previous - start,
        "largest_gap_us": largest_gap,
        "energy_mj": energy_mj,
        "sampled_peak_current_ma": peak_ma,
        "confirmed_effects": confirmed_effects,
        "mj_per_confirmed_effect": energy_mj / confirmed_effects if confirmed_effects else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="CSV with " + ",".join(HEADER))
    parser.add_argument("--max-gap-us", type=int, required=True, help="largest allowed interval")
    parser.add_argument("--confirmed-effects", type=int, required=True,
                        help="unique effects independently verified at the receiver in this window")
    args = parser.parse_args()
    try:
        with args.csv.open(newline="", encoding="utf-8-sig") as file:
            result = integrate(file, max_gap_us=args.max_gap_us,
                               confirmed_effects=args.confirmed_effects)
        print(json.dumps(result, allow_nan=False))
    except (OSError, ValueError, OverflowError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
