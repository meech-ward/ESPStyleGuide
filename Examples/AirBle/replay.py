"""Reconcile both USB endpoints. Each pair is followed by a publisher restart."""
from collections import Counter
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PUBLISHER = "952ee85c65792c316a6ae38082576aba6171e80f41fe10c4e394393f2279b8c4"
SUBSCRIBER = "35a75330489b854770d0efd4b2056203e0541814636477e5edebb27806b9c334"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(text):
    rows = []
    previous = 0
    for raw in text.splitlines():
        stamp, endpoint, message = raw.split(" ", 2)
        require(int(stamp) >= previous and endpoint in {"P", "C", ">P", ">C", "END"}, raw)
        previous = int(stamp)
        rows.append((previous, endpoint, message))
    require(rows and rows[-1][1:] == ("END", "PASS"), "Incomplete trial")
    return rows[:-1]


def control_path(key, restart):
    """Required events in these recordings, ordered by the subscriber's attempts."""
    for attempt in (range(18, 21) if restart else range(1, 18)):
        if attempt in (1, 7, 17, 18, 19):
            yield ">WATCH " + key
            yield "WATCH name=" + key
        yield f"SCAN attempt={attempt}"
        if attempt == 18:  # Cancelled before connecting.
            yield ">STOP"
            yield "STOPPED 18"
            continue
        if attempt in (1, 4, 5, 16):  # Failed scans while the C6 was absent.
            delay = {1: 250, 4: 500, 5: 1000, 16: 500}[attempt]
            yield f"RETRY attempt={attempt} stage=scan code=13 delay_ms={delay}"
            if attempt == 1:
                yield "OFFLINE 1"
            if attempt == 16:  # STOP during backoff.
                yield ">STOP"
                yield "STOPPED 16"
            continue
        yield f"CONNECTED attempt={attempt}"
        yield f"SUBSCRIBED attempt={attempt}"
        if attempt == 2:
            yield ">WATCH " + key
            yield "WATCH rejected=busy"
            yield "AIR refused"
        if attempt == 6:
            yield "timer 8"
            yield "status 8"
        if attempt in (6, 17, 20):
            yield ">STOP"
            yield f"DISCONNECTED attempt={attempt} reason=534"
            yield f"STOPPED {attempt}"
        else:
            code = 520 if attempt == 19 else 531
            yield f"DISCONNECTED attempt={attempt} reason={code}"
            yield f"RETRY attempt={attempt} stage=stream code={code} delay_ms=250"
            yield f"OFFLINE {attempt}"


def check(text, prior=None, *, early=False):
    rows = parse(text)
    restart = prior is not None
    first_seq = 10 if restart else 0
    key = next((line[6:] for _, role, line in rows if role == ">C" and line.startswith("WATCH ")), "")
    require(re.fullmatch("[0-9a-f]{8}", key), "Wrong name")
    requests = [(role, line) for _, role, line in rows if role.startswith(">")]
    start, watch = (">P", "START " + key), (">C", "WATCH " + key)
    stop, pause, drop = (">C", "STOP"), (">P", "PAUSE"), (">P", "DROP")
    hello = [(">P", "HELLO"), (">C", "HELLO")]
    two = (">P", "SAMPLE 2")
    if restart:
        expected = hello + [watch, stop, start, watch, (">P", "SAMPLE 4"), (">P", "RESET"),
                            (">P", "HELLO"), start, two, stop, pause]
    else:
        expected = hello + [watch, start, watch, (">P", "SAMPLE 8"), two, drop, pause, start]
        expected += hello + [stop, watch] + [drop] * 8 + [pause, stop, start, watch, two, stop, pause]
    extra = len(requests) - len(expected) - 2
    require(0 <= extra < 20 and requests == expected + [hello[0]] * extra + hello, "Wrong commands")

    offers = {} if prior is None else dict(prior)
    last = first_seq
    boot = None
    changed = False
    active = None
    subscribed = None
    last_payload = None
    initial = final = pub = None
    reads, received, emitted, skips = [], [], [], []
    samples_read = []
    offered_at = {}
    links, subscriptions, enabled, stops = [], [], [], []
    last_age = {}
    reconnect_ms = []
    last_drop = None
    identities = {"C": 0, "P": 0}
    path, publisher = [], Counter()
    peer_checks = []
    reports = 0
    for stamp, role, line in rows:
        if role.startswith(">"):
            if (role, line) == drop:
                last_drop = stamp
            if role == ">C" and line != "HELLO":
                path.append(">" + line)
            continue
        require(role in identities, "Extra end marker")
        tokens = line.split()
        kind = tokens.pop(0)
        if role == "P" and kind == "AIR":
            kind = tokens.pop(0)
        data = dict(word.split("=", 1) for word in tokens)
        require(len(data) == len(tokens), line)
        if kind == "BLE":
            ident = ("peripheral", PUBLISHER) if role == "P" else ("central", SUBSCRIBER)
            require((data["role"], data["elf"]) == ident and data["sdk"] == "v6.1.1", line)
            require(min(int(data[k]) for k in ("free", "min", "largest", "app_stack_left",
                                              "host_stack_left")) > 0, line)
            identities[role] += 1
        elif role == "P":
            publisher[kind] += 1
            if kind == "refused":
                path.append(line)
            if kind == "stats":
                pub = data
                require(int(pub["sample_stack"]) >= 5112, "Sampler stack below recorded margin")
                if len(stops) == 3:
                    peer_checks.append((stamp - stops[-1], pub["connected"]))
                if boot and pub["boot"] != boot:
                    require(restart and last == 11 and not changed and pub["seq"] == "0", line)
                    changed, last = True, 0
                boot = pub["boot"]
                require(re.fullmatch("[0-9a-f]{8}", boot) and int(boot, 16) and
                        int(pub["seq"]) == last and pub["failed"] == "0", line)
            elif kind == "offer":
                last += 1
                require(data["boot"] == boot and int(data["seq"]) == last, line)
                payload = tuple(int(data[k]) for k in ("ppm", "temp_mc", "rh_milli"))
                require(0 < payload[0] <= 65535 and -45000 <= payload[1] <= 130000
                        and 0 <= payload[2] <= 100000, line)
                require((boot, last) not in offers, "Repeated offer")
                at = int(data["time_ms"])
                if boot in offered_at:
                    require(at > offered_at[boot], "Sensor clock moved backwards")
                offered_at[boot] = at
                offers[boot, last] = payload
            elif kind == "notify":
                require(data["status"] == "0" and int(data["seq"]) == last, line)
                emitted.append((boot, last))
            elif kind == "skip":
                skips.append(int(data["seq"]))
            elif kind == "subscribe":
                if data["enabled"] == "1":
                    enabled.append(data["session"])
            elif kind == "read":
                require(int(data["seq"]) == last and data["error"] == "0", line)
                reads.append((last, min(int(data["age_ms"]), 65535)))
            elif kind in {"advertise", "pause", "drop", "start"}:
                require(data["status"] == "0", line)
            elif kind == "done":
                require(data["count"] == data["offered"] and data["error"] == "0", line)
            else:
                require(kind in {"begin", "refused", "connected", "disconnected"}, line)
        elif kind == "CONNECTED":
            path.append(line)
            require(active is None, "Overlapping connections")
            active = data["attempt"]
            links.append(active)
        elif kind == "SUBSCRIBED":
            path.append(line)
            require(active == data["attempt"] and subscribed is None, line)
            subscribed = active
            subscriptions.append(active)
        elif kind == "DISCONNECTED":
            path.append(line)
            require(active == data["attempt"], line)
            active = subscribed = None
        elif kind == "AIR":
            seq, age = int(data["seq"]), int(data["age_ms"])
            source, state = data["transport"], data["state"]
            require(data["error"] == "0", line)
            if source == "link":
                path.append("OFFLINE " + data["attempt"])
                require(active is None and state == "OFFLINE" and
                        seq == (last_payload[1] if last_payload else 0), line)
            else:
                require(subscribed == data["attempt"] and source in {"read", "notify", "timer", "status"}, line)
                require(state == ("WAITING" if not seq else "STALE" if age >= 12000 else "LIVE"), line)
                if source == "read":
                    require(reads and reads[0][0] == seq and reads[0][1] <= age,
                            "Read disagrees with publisher")
                    reads.pop(0)
                    samples_read.append(seq)
                    if last_drop is not None:
                        reconnect_ms.append(stamp - last_drop)
                        last_drop = None
                if source in {"timer", "status"}:
                    require(state == "STALE" and seq == 8, line)
                    require(source != "timer" or age == 12001, "Changed expiry observation")
                    path.append(f"{source} {seq}")
                if source == "notify":
                    require(state == "LIVE", line)
                    received.append((data["boot"], seq))
            item = (data["boot"], seq)
            values = tuple(int(data[k]) for k in ("ppm", "temp_mc", "rh_milli"))
            if seq:
                require(offers.get(item) == values, "Payload or boot mismatch")
                require(source == "link" or data["boot"] == boot, "Previous boot delivered")
                require(age >= last_age.get(item, 0), "Younger replay of same reading")
                last_age[item] = age
                last_payload = item
            else:
                require(data["boot"] == "00000000" and values == (0, 0, 0) and age == 0, line)
                last_payload = None
        elif kind in {"CENTRAL", "STOPPED"}:
            require(data["drops"] == "0" and int(data["stack"]) >= 3584, line)
            reports += 1
            if kind == "STOPPED":
                path.append("STOPPED " + data["attempts"])
                require(not active and data["phase"] == "idle", line)
                stops.append(stamp)
                last_payload = None
            initial = initial or data
            final = data
        else:
            require(kind in {"RETRY", "SCAN", "WATCH"}, line)
            path.append(line)

    count = 2 if restart else 13
    require(identities == {"C": 2 if restart else 3, "P": 3 + extra}, identities)
    require(changed == restart and last == (2 if restart else 10), "Wrong boot or sample count")
    require(links == subscriptions and len(links) == len(enabled) == count and len(set(links)) == count,
            "Every connection needs a new subscription")
    require(samples_read == ([10, 0] if restart else [0, 1, 4] + [8] * 10), "Wrong resubscription reads")
    require(not reads and not active and len(stops) == (2 if restart else 3), "Incomplete shutdown")
    require(skips == ([] if restart else [3, 4]), "Missing gap")
    require(emitted == received and len(received) == (3 if restart else 8), "Notification loss")
    require(len(reconnect_ms) == (0 if restart else 9), "Missing automatic reconnect")
    require(final["phase"] == "idle" and pub["subscribed"] == pub["active"] == pub["busy"] == "0",
            "Still running")
    require(pub["connected"] == ("1" if early else "0"), "Peer state changed")
    if not restart:
        # These timings apply only to the recorded trials.
        expected_peer = [(6, "1")] if early else [(6, "1"), (61, "0")]
        expected_ms = ([795, 660, 660, 660, 660, 690, 690, 660, 705] if early else
                       [735, 675, 660, 675, 660, 660, 660, 660, 810])
        require(peer_checks == expected_peer, "Peer checks after STOPPED changed")
        require(reconnect_ms == expected_ms, "DROP to read observations changed")
    require(int(pub["queued"]) == (2 if restart else 8) and int(pub["skipped"]) == (0 if restart else 2),
            "Publisher accounting mismatch")
    require(int(pub["disconnects"]) == (1 if restart else 13 - int(early)), "Missing disconnect")
    for field in ("links", "subscriptions", "reads", "notifications"):
        require(int(final[field]) - int(initial[field]) == (len(emitted) if field == "notifications" else count),
                "Wrong " + field)
    require(path == list(control_path(key, restart)), "Scan, retry, refusal or shutdown path changed")
    require(reports == identities["C"] + len(stops), "Missing central report")
    # Include both subscription edges. The first capture ended before the
    # publisher observed the last disconnect. Reset omits one as well.
    completed = count - int(early or restart)
    expected_pub = Counter(stats=identities["P"], connected=count, disconnected=completed,
                           subscribe=count + completed, read=count, notify=len(received),
                           offer=3 if restart else 10, begin=2, done=1 if restart else 2,
                           start=2 if restart else 3, pause=1 if restart else 3)
    if not restart:
        expected_pub.update(advertise=10, drop=9, skip=2, refused=1)
    require(publisher == expected_pub, "Publisher observation counts changed")
    return offers, reconnect_ms


def run():
    for number in (1, 2):
        directory = HERE / "results"
        offers, delays = check((directory / f"pair{number}.txt").read_text(), early=number == 1)
        check((directory / f"restart{number}.txt").read_text(), offers)
        print(f"AirBle pair {number} and restart passed. DROP to read in ms: {delays}")


if __name__ == "__main__":
    run()
