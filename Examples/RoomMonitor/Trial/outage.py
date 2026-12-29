"""Cross-check the isolated station outage against the S3 console and round panel."""
import re

from report import BLE, BOOT, PANEL, READ, SAMPLE, SET, require
from Archive.reconcile import FINISH


def station(lines):
    # Use the actual station events, not the DROP command or its confirmation.
    leases = [i for i, line in enumerate(lines) if line == "WIFI lease" or line.startswith("WIFI ip=")]
    drops = [i for i, line in enumerate(lines) if line.startswith("WIFI disconnected ")]
    links = [i for i, line in enumerate(lines) if line.startswith(("BLE connected", "BLE down", "BLE reset"))]
    require(len(leases) == 2 and len(drops) == 1 and lines.count("WIFI drop=ESP_OK") == 1,
            "expected one station interruption and a new lease")
    down, up = drops[0], leases[1]
    require(leases[0] < lines.index("WIFI drop=ESP_OK") < up, "wrong DROP window")
    require(len(links) == 2 and lines[links[0]] == "BLE connected" and lines[links[1]].startswith("BLE down ")
            and leases[0] < links[0] < down < up < links[1], "BLE did not span the station outage")
    boots = [r[1] for line in lines if (r := BOOT.fullmatch(line))]
    require(len(boots) == 1, "expected one monitor boot")
    samples, edits, interrupted, failures = {}, [], [], []
    recovered = None
    opens = 0
    for i, line in enumerate(lines):
        if row := SAMPLE.fullmatch(line):
            seq = int(row[1])
            require(seq == len(samples) + 1, "missing or reordered conversion")
            samples[seq] = row
            if down < i < up:
                require(row[9] == "queued", "offline reading was not offered")
                interrupted.append(seq)
        elif down < i < up and line.startswith("ARCHIVE open "):
            opens += 1
        elif row := FINISH.fullmatch(line):
            if down < i < up:
                require(row[2] == "transport" and opens == 2, "expected two failed opens per offline job")
                opens = 0
                failures.append(int(row[1]))
            elif i > up and recovered is None:
                require(row[2] == "ack", "first post-lease job unconfirmed")
                recovered = int(row[1])
        elif line.startswith("BLE edit "):
            row = BLE.fullmatch(line)
            require(down < i < up and row and row[1] == "0" and int(row[2]) > 0
                    and row[3] and 0 < int(row[3]) <= 6144,
                    "expected a successful BLE edit with a NimBLE host stack measurement during the outage")
            edits.append((len(samples), int(row[2]), int(row[3])))
    require(not opens and interrupted == failures == list(range(7, 14)), "outage must span conversions and failed jobs 7–13")
    require(recovered == interrupted[-1] + 1 and recovered in samples, "missing first post-lease receipt")
    require(len(edits) == 2 and interrupted[0] <= edits[0][0] < edits[1][0] < interrupted[-1], "missing offline edits")
    return boots[0], samples, interrupted, recovered, edits


def console_reads(lines, boot, samples, interrupted, edits):
    # The wire value carries no conversion ID. For this run each read/write
    # had the same latest monitor USB sequence before and after the command.
    rows = iter(lines)
    reads, writes = [], []
    revision, limit, changed, previous = 1, 1000, 0, 0
    closed = verified = pending = False
    for line in rows:
        before = re.fullmatch(r"BEFORE seq=(\d+)", line)
        require(before and int(before[1]) in samples and int(before[1]) >= previous, "bad command window")
        seq = int(before[1])
        command, reply = next(rows, ""), next(rows, "")
        require(not verified, "unexpected command after checking disconnect")
        if closed:
            require(command == "COMMAND ID", "missing final connection check")
        if pending:
            require(command == "COMMAND READ" and seq == changed, "missing immediate edit readback")
            pending = False
        if command in ("COMMAND READ", "COMMAND CONNECT"):
            explicit = command == "COMMAND READ"
            expected = "COMMAND READ" if reads else "COMMAND CONNECT"
            require(command == expected and READ.fullmatch(reply), "missing BLE connection or read")
            value = dict(field.split("=") for field in reply.split()[1:])
            require(value["boot"] == boot and value["ppm"] == samples[seq][3] and value["default"] == "0"
                    and value["armed"] == str(int(explicit)) and value["fault"] == "0"
                    and value["storage_fault"] == value["uncertain"] == "0", "inconsistent BLE reading")
            require(int(value["revision"]) == revision and int(value["limit"]) == limit
                    and value["latest"] == ("saved" if changed else "none")
                    and value["warning"] == ("awaiting" if changed == seq else "normal"),
                    "BLE readback disagrees with edit history")
            if not explicit:
                require(next(rows, "") == "CONNECTED target=RoomAir", "missing connection confirmation")
            reads.append(seq)
        elif command.startswith("COMMAND SET "):
            result = SET.fullmatch(reply)
            require(result and result["att"] == "0" and command == "COMMAND SET " + result["ppm"]
                    and reads and reads[-1] == seq, "missing read or incorrect write response")
            revision, limit, changed = revision + 1, int(result["ppm"]), seq
            writes.append((seq, limit))
            pending = True
        elif command == "COMMAND DISCONNECT":
            require(seq > interrupted[-1] and re.fullmatch(r"DOWN reason=\d+", reply), "premature BLE disconnect")
            closed = True
        else:
            require(closed and reply.startswith("ID ") and " linked=0 " in reply,
                    "unexpected console command")
            verified = True
        require(next(rows, "") == "END PASS", "missing successful command completion")
        after = re.fullmatch(r"AFTER seq=(\d+)", next(rows, ""))
        require(after and int(after[1]) in samples and
                (int(after[1]) == seq or (command == "COMMAND ID" and int(after[1]) > seq)), "bad command end")
        previous = int(after[1])
    first, second = edits[0][0], edits[1][0]
    require(verified and writes == [(first, 900), (second, 1000)], "wrong BLE edits or final connection state")
    offline = [seq for seq in reads if seq in interrupted]
    require(reads[0] < interrupted[0] and reads[-1] > interrupted[-1], "missing reads around station outage")
    require(offline.count(first) == offline.count(second) == 2 and offline[-1] > second,
            "missing reads before and after offline edits")
    for seq, row in samples.items():
        expected = (1, 1000) if seq <= first else (2, 900) if seq <= second else (3, 1000)
        require((int(row[6]), int(row[7])) == expected, f"monitor applied the wrong setting at {seq}")
    return offline


def check_outage(monitor, console, views):
    boot, samples, interrupted, recovered, edits = station(monitor)
    reads = console_reads(console, boot, samples, interrupted, edits)
    retained = interrupted[0] - 1
    states, ages = [], []
    for line in views:
        if not line.startswith("DISPLAY state="):
            continue
        row = PANEL.fullmatch(line)
        require(row and row[5] == boot, "wrong panel boot or trace format")
        seq = int(row[2])
        if retained <= seq <= recovered:
            require(row.groups()[5:] == samples[seq].groups()[2:5], "panel value changed")
            event = row[1], seq
            if not states or event != states[-1]:
                states.append(event)
            if row[1] == "OFFLINE":
                ages.append(int(row[3]))
    require(states == [("LIVE", retained), ("OFFLINE", retained), ("LIVE", recovered)],
            "panel did not retain and recover the expected readings")
    require(ages == sorted(ages) and ages[-1] >= 12, "retained reading did not age through the outage")
    return dict(offline_ids=interrupted, conversion_span_ms=int(samples[interrupted[-1]][2]) - int(samples[interrupted[0]][2]),
                read_windows=reads, edit_windows=[seq for seq, _, _ in edits],
                save_service_us=[us for _, us, _ in edits], minimum_ble_stack=min(stack for _, _, stack in edits),
                retained_seq=retained, oldest_retained_s=ages[-1], first_live_and_ack=recovered)
