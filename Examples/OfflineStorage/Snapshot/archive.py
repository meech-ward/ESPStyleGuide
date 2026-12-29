"""Preserve one stopped Room Monitor queue as a new, private SQLite archive."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import ssl
from tempfile import NamedTemporaryFile

COLUMNS = "destination,boot,sequence,time_ms,ppm,temp_mc,rh_milli"
SCHEMA = (
    "CREATE TABLE source(csv_sha256 TEXT, ca_sha256 TEXT)",
    """CREATE TABLE pending(
        position INTEGER PRIMARY KEY, destination TEXT, boot TEXT, sequence INTEGER,
        time_ms INTEGER, ppm INTEGER, temp_mc INTEGER, rh_milli INTEGER,
        UNIQUE(boot,sequence))""",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ca_digest(path):
    # Match the PEM normalization performed by RoomMonitor/build.sh.
    pem = path.read_bytes().replace(b"\r\n", b"\n")
    require(re.fullmatch(rb"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?", pem),
            "Expected one public CA certificate")
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem.decode("ascii"))
    return sha256(pem).hexdigest()


def decode(raw, ca):
    lines = raw.decode("ascii").split("\n")
    require(lines[0] == COLUMNS and lines[-1] == "" and 1 <= len(lines) - 2 <= 3969,
            "Expected 1 to 3969 complete readings from Snapshot/read.sh")
    expected = sha256(("telemetry.test/" + ca).encode("ascii")).hexdigest()[:16]
    last = {}
    for i, line in enumerate(lines[1:-1], 1):
        destination, boot, seq, ms, ppm, temp, rh = line.split(",")
        require(destination == expected and int(destination, 16), f"Wrong receiver at reading {i}")
        require(re.fullmatch("[0-9a-f]{16}", boot) and int(boot, 16), f"Invalid boot at reading {i}")
        seq, ms, ppm, temp, rh = map(int, (seq, ms, ppm, temp, rh))
        previous, time_ms = last.get(boot, (0, 0))
        require(previous < seq < 2**32 and time_ms <= ms < 2**63, f"Invalid order at reading {i}")
        require(0 <= ppm <= 65535 and -45000 <= temp <= 130000 and 0 <= rh <= 100000,
                f"Invalid measurement at reading {i}")
        last[boot] = seq, ms
        yield i, destination, boot, seq, ms, ppm, temp, rh


def verify(path, raw, source=None):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite check failed")
        schema = [sql for sql, in db.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid")]
        require([" ".join(sql.split()) for sql in schema] == [" ".join(sql.split()) for sql in SCHEMA],
                "Unexpected archive schema")
        metadata = db.execute("SELECT csv_sha256, ca_sha256 FROM source").fetchall()
        require(len(metadata) == 1 and (source is None or metadata == [source]), "Archive metadata changed")
        digest, ca = metadata[0]
        require(digest == sha256(raw).hexdigest() and isinstance(ca, str) and re.fullmatch("[0-9a-f]{64}", ca),
                "Archive digest mismatch")
        # Rendering numeric fields from SQLite also rejects noncanonical input.
        csv = bytearray((COLUMNS + "\n").encode("ascii"))
        rows = db.execute(f"SELECT position,{COLUMNS} FROM pending ORDER BY position")
        for i, (position, *row) in enumerate(rows, 1):
            require(position == i, "Missing or shifted queue position")
            csv.extend((",".join(map(str, row)) + "\n").encode("ascii"))
        require(csv == raw, "Archive differs from input. Use the original unedited CSV")
        return ca


def preserve(csv, ca, out):
    if os.path.lexists(out):
        raise FileExistsError("Choose a new archive path")
    raw = csv.read_bytes()
    source = sha256(raw).hexdigest(), ca_digest(ca)
    rows = list(decode(raw, source[1]))
    with NamedTemporaryFile(dir=out.parent) as stage:
        with closing(sqlite3.connect(stage.name)) as db, db:
            db.execute("PRAGMA synchronous=EXTRA")
            for sql in SCHEMA:
                db.execute(sql)
            db.execute("INSERT INTO source VALUES(?,?)", source)
            db.executemany("INSERT INTO pending VALUES(?,?,?,?,?,?,?,?)", rows)
        verify(Path(stage.name), raw, source)
        # Publish the closed, verified file only if the name is still unused.
        os.link(stage.name, out)
    return len(rows), source[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="exact output of Snapshot/read.sh")
    parser.add_argument("--ca", type=Path, required=True, help="original public CA PEM")
    parser.add_argument("--out", type=Path, required=True, help="new archive file")
    args = parser.parse_args()
    try:
        count, digest = preserve(args.csv, args.ca, args.out)
        print(f"Verified {count} pending readings, CSV sha256={digest}")
    except (ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(f"Could not archive pending readings. {error}")
