"""Build a self-contained history report from the Wi-Fi receiver's SQLite file."""

import argparse
from contextlib import closing
from html import escape
import json
from pathlib import Path
import sqlite3


def open_history(path):
    # mode=ro also prevents creating a new empty file on a typo.
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def has_attempts(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attempts'").fetchone()


def attempts(db, boot):
    if not has_attempts(db):
        return []
    query = """SELECT id,first_seq,requested,offered,stored,dropped,error
               FROM attempts WHERE boot=? ORDER BY id"""
    result = []
    for row in db.execute(query, (boot,)):
        if any(v is not None and (not isinstance(v, int) or abs(v) >= 2**53) for v in row):
            raise ValueError("Invalid attempt data.")
        number, first, requested, offered, stored, dropped, error = row
        if (None in (number, first, requested, stored) or min(number, first, requested) <= 0 or
                not 0 <= stored <= requested <= 10_000):
            raise ValueError("Invalid attempt counts.")
        if (offered, dropped, error) != (None, None, None):
            if (None in (offered, dropped, error) or not 0 <= dropped <= offered <= requested or
                    stored > offered - dropped or not error and offered != requested):
                raise ValueError("Invalid batch outcome.")
        result.append(dict(id=number, first=first, requested=requested, offered=offered,
                           stored=stored, dropped=dropped, error=error))
    return result


def batch_summary(items):
    failed = sum(bool(b["error"]) for b in items)
    unknown = sum(b["error"] is None for b in items)
    short = sum(b["requested"] - b["offered"] for b in items if b["offered"] is not None)
    dropped = sum(b["dropped"] or 0 for b in items)
    def quantity(n, word):
        return f"{n} {word}" + ("" if n == 1 else "s")
    return (f"{quantity(len(items), 'attempt')} · {failed} failed · {unknown} unknown · "
            f"{quantity(short, 'unproduced reading')} · {quantity(dropped, 'queue drop')}")


def batch_panel(items):
    rows = []
    for b in items:
        result, short = "Unknown", None
        if b["error"] is not None:
            result = f"Error {b['error']}" if b["error"] else "Completed"
            short = b["requested"] - b["offered"]
        values = (b["id"], b["first"], b["requested"], b["offered"], short,
                  b["dropped"], b["stored"], result)
        cells = "".join(f"<td>{'—' if value is None else escape(str(value))}</td>" for value in values)
        warning = b["error"] != 0 or b["dropped"] or b["stored"] != b["offered"]
        rows.append(("<tr data-gap>" if warning else "<tr>") + cells + "</tr>")
    tone = "amber" if any(b["error"] != 0 or b["stored"] != b["offered"] for b in items) else "jade"
    return f"""
    <section class="records panel" aria-labelledby="batchTitle" style="margin-bottom:20px">
        <div class="row split"><h2 id="batchTitle">Batch outcomes <span class="sub">Whole boot</span></h2>
            <strong style="color:var(--{tone})">{batch_summary(items)}</strong></div>
        <div class="scroll" tabindex="0" aria-label="Recorded attempts" style="max-height:18rem">
            <table><thead><tr><th>Attempt</th><th>First ID</th><th>Requested</th><th>Produced</th>
                <th>Unproduced</th><th>Queue drops</th><th>Stored</th><th>Sampler</th></tr></thead>
                <tbody>{''.join(rows)}</tbody></table>
        </div>
        <p class="sub" style="padding:14px 20px">Only readings the sampler produced have sequence IDs.
            A failed attempt can leave every ID accounted for. A dash means the outcome was unobserved.</p>
    </section>"""


def window(db, boot, first, count, recovery=None):
    if not (1 <= count <= 10_000 and 1 <= first and first + count <= 2**32):
        raise ValueError("Choose 1–10,000 expected samples with positive 32-bit sequence numbers.")
    if recovery is not None and not first < recovery < first + count:
        raise ValueError("The first recovery sequence must leave samples on both sides.")
    if not db.execute("SELECT 1 FROM samples WHERE boot=? LIMIT 1", (boot,)).fetchone():
        if attempts(db, boot):
            raise ValueError("This boot has no stored rows. Use --attempts to inspect its batch outcomes.")
        raise ValueError("Unknown boot. Use --list to see recorded boots.")
    rows = [None] * count
    query = """SELECT seq, ppm, temp_mc, rh_milli, time_ms FROM samples
               WHERE boot=? AND seq>=? AND seq<? ORDER BY seq"""
    for seq, *values in db.execute(query, (boot, first, first + count)):
        if not isinstance(seq, int) or not first <= seq < first + count:
            raise ValueError("Invalid sequence in samples.")
        if rows[seq - first] is not None:
            raise ValueError(f"Duplicate sequence {seq} in the selected boot.")
        for value in values:
            if value is not None and (not isinstance(value, int) or abs(value) >= 2**53):
                raise ValueError(f"Unrepresentable reading at sequence {seq}.")
        rows[seq - first] = values
    data = {"boot": boot, "first": first, "recovery": recovery, "rows": rows}
    if items := attempts(db, boot):
        data["attempts"] = items
    return data


def render(data, source):
    template = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    # A boot token from a file must never terminate the JSON script element.
    payload = json.dumps({**data, "source": source}, separators=(",", ":")).replace("<", "\\u003c")
    items = data.get("attempts")
    if not data["rows"]:
        # An attempts-only report remains useful even if no sequence was issued.
        head = template.split("<body>", 1)[0]
        return f"""{head}<body><main class="wrap"><h1>Batch history</h1>
        <p id="summary">Boot {escape(data['boot'])}</p>{batch_panel(items)}</main>
        <script type="application/json" id="history">{payload}</script></body></html>"""
    complete = ("Every ID in this range is stored. Check batch outcomes for sensor failures."
                if items else "Every expected sample is present.")
    label = 'simulated:"Simulated SCD4x · host",' if source == "simulated" else ""
    # Legacy sample-only pages must still reproduce byte for byte.
    labels = {
        "__SIM_SOURCE__": label,
        "__BATCHES__": batch_panel(items) if items else "",
        "__COMPLETE__": complete,
        "__COVERAGE__": "ID coverage" if items else "Coverage",
        "__MISSING__": "Missing IDs" if items else "Missing samples",
        "__BEFORE__": "issued IDs" if items else "samples",
    }
    for marker, text in labels.items():
        template = template.replace(marker, text)
    return template.replace("__HISTORY_PAYLOAD__", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list stored rows and sequence bounds per boot")
    mode.add_argument("--boot", help="one boot token from --list")
    parser.add_argument("--first", type=int, help="first expected sequence, inclusive")
    parser.add_argument("--attempts", action="store_true", help="show only batch outcomes for --boot")
    end = parser.add_mutually_exclusive_group()
    end.add_argument("--last", type=int, help="last expected sequence, inclusive")
    end.add_argument("--count", type=int, help="expected sample count, including gaps")
    parser.add_argument("--recovery-start", type=int, help="first sequence in a known recovery batch")
    parser.add_argument("--source", choices=("generated", "scd4x", "simulated", "unknown"), default="unknown",
                        help="source confirmed from the board, not recorded in SQLite")
    parser.add_argument("-o", "--output", type=Path, help="destination .html file")
    args = parser.parse_args()
    try:
        with closing(open_history(args.database)) as db:
            db.execute("BEGIN")  # Select samples and outcomes at the same point in time.
            if args.list:
                if args.attempts:
                    parser.error("Use --attempts with --boot.")
                print("Boot\tFirst stored\tLast stored\tStored")
                query = "SELECT boot, min(seq), max(seq), count(*) FROM samples GROUP BY boot"
                if has_attempts(db):
                    query += """ UNION SELECT boot, NULL, NULL, 0 FROM attempts
                                 WHERE NOT EXISTS (SELECT 1 FROM samples WHERE samples.boot=attempts.boot)"""
                for group in db.execute(query + " ORDER BY boot"):
                    print(*group, sep="\t")
                    if items := attempts(db, group[0]):
                        print("   ", batch_summary(items))
                return
            if not args.output or args.output.suffix.lower() != ".html" or (
                    args.output.exists() and args.output.samefile(args.database)):
                parser.error("Choose an HTML destination separate from the database.")
            if args.attempts:
                if any(value is not None for value in (args.first, args.last, args.count, args.recovery_start)):
                    parser.error("--attempts includes the whole boot. Omit sequence bounds.")
                items = attempts(db, args.boot)
                if not items:
                    parser.error("No batch attempts recorded for this boot.")
                data = dict(boot=args.boot, rows=[], attempts=items)
            else:
                if args.first is None or (args.last is None and args.count is None):
                    parser.error("Supply --first and either --last or --count, or use --attempts.")
                count = args.count if args.last is None else args.last - args.first + 1
                data = window(db, args.boot, args.first, count, args.recovery_start)
        args.output.write_text(render(data, args.source), encoding="utf-8")
        if data["rows"]:
            missing = data["rows"].count(None)
            print(f"Selected IDs {count}, stored {count - missing}, missing {missing}.")
        if data.get("attempts"):
            print("Whole boot ·", batch_summary(data["attempts"]))
        print("Wrote", args.output)
    except (sqlite3.Error, ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
