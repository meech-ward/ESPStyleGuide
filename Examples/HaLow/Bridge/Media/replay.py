"""Check RTP arrival times and rebuild a received MPEG transport stream for playback."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

PAYLOAD = 7 * 188
NULL = (b"\x47\x1f\xff\x10" + bytes([255]) * 184) * 7
RATES = (600, 1600, 3200, 5200, 7200)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def due(seq, rate):
    return seq * PAYLOAD * 8000 // rate


def inspect(trace):
    rate, size = trace["kbps"], trace["bytes"]
    require(type(rate) is int and rate in RATES and type(size) is int and
            0 < size <= 12_000_000 and size % 188 == 0, "Invalid transport parameters")
    require(trace["network"] in ("loopback", "ethernet") and trace["format"] == 1, "Wrong capture type")
    count = (size + PAYLOAD - 1) // PAYLOAD
    tx, rx = trace["tx_us"], trace["rx"]
    require(len(tx) == count and len(rx) <= count * 2, "Wrong packet count")
    previous = -1
    for seq, stamp in enumerate(tx):
        require(type(stamp) is int and stamp >= max(previous, due(seq, rate)), "Bad sender clock")
        previous = stamp
    seen = {}
    previous = highest = -1
    reordered = duplicates = 0
    for seq, stamp in rx:
        require(type(seq) is int and 0 <= seq < count and type(stamp) is int and
                max(previous, tx[seq]) <= stamp <= due(count, rate) + 2_000_000, "Bad arrival")
        previous = stamp
        if seq in seen:
            duplicates += 1
            continue
        reordered += seq < highest
        highest = max(seq, highest)
        seen[seq] = stamp
    late = sorted(stamp - due(seq, rate) for seq, stamp in seen.items())
    same = trace["original"] == trace["received"]
    require(all(isinstance(trace[key], str) and len(trace[key]) == 64 and
                set(trace[key]) <= set("0123456789abcdef") for key in ("original", "received")), "Bad digest")
    require(len(seen) != count or same, "Complete stream failed content verification")
    sent_late = max(stamp - due(i, rate) for i, stamp in enumerate(tx))
    return dict(sent=count, received=len(seen), missing=count - len(seen), identical=same,
                duplicate=duplicates, reordered=reordered, max_send_slip_us=sent_late,
                p95_us=late[(95 * len(late) - 1) // 100] if late else None,
                max_us=late[-1] if late else None,
                late={str(ms): sum(x > ms * 1000 for x in late) for ms in (40, 80, 160, 250)})


def extract(capture, output, budget_ms=None):
    with capture.open("rb") as stream:
        trace = json.loads(stream.readline(2_000_000))
        data = stream.read(12_000_001)
    require(inspect(trace) == trace["stats"], "Wrong summary")
    require(len(data) == trace["bytes"] and sha256(data).hexdigest() == trace["received"], "Bad stream")
    if budget_ms is not None:
        timely = {i for i, stamp in trace["rx"] if stamp <= due(i, trace["kbps"]) + budget_ms * 1000}
        data = b"".join(data[i:i + PAYLOAD] if i // PAYLOAD in timely else NULL
                        for i in range(0, len(data), PAYLOAD))[:len(data)]
    with output.open("xb") as fp:
        fp.write(data)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--extract", type=Path, help="extract .ts from a binary capture")
    parser.add_argument("--budget-ms", type=int, choices=(40, 80, 160, 250))
    args = parser.parse_args()
    if args.extract:
        result = extract(args.input, args.extract, args.budget_ms)
        print(json.dumps(result, separators=(",", ":")))
    else:
        require(args.budget_ms is None, "Budget requires --extract")
        result = json.loads(args.input.read_bytes())
        require(inspect(result) == result["stats"], "Wrong summary")
        print(args.input.name, json.dumps(result["stats"]))
