"""Check the deliberate web/BLE race and bracketed USB reads on this bench."""
import re

from report import BLE, READ, SAMPLE, SET, require


def compare_edits(monitor, console):
    issued = [(int(row["ppm"]), int(row["att"]))
              for line in console if (row := SET.fullmatch(line))]
    served = [int(row[1]) for line in monitor if (row := BLE.fullmatch(line))]
    require(issued == [(1150, 129), (399, 128), (400, 0), (0, 0), (1000, 0)],
            "unexpected BLE write or acknowledgement")
    require(served == [att for _, att in issued], "service and console disagree on BLE writes")
    reads = [dict(field.split("=") for field in line.split()[1:]) for line in console if READ.fullmatch(line)]
    require(reads and reads[0]["armed"] == "0" and reads[0]["limit"] == "900" and
            reads[0]["revision"] == "1", "reconnection must read the restored setting unarmed")
    require([r["warning"] for r in reads if r["limit"] == "400"] == ["awaiting", "pending", "active"],
            "wrong warning progression")
    require(any(r["latest"] == "conflict" and r["limit"] == "1100" for r in reads) and
            any(r["latest"] == "conflict" and r["limit"] == "400" for r in reads),
            "both winners must survive the conflicting edit")
    require(any(r["warning"] == "disabled" and r["limit"] == "0" for r in reads),
            "zero failed to disable the warning")


def check_reconnect(console):
    """The same command must fail for two different reasons across reconnect."""
    starts = [i for i, line in enumerate(console) if line == "COMMAND DISCONNECT"]
    require(len(starts) == 2, "expected disconnect before the offline write and at the end")
    rows = iter(line for line in console[starts[0]:] if not line.startswith(("BEFORE ", "AFTER ")))

    def expect(*events):
        for event in events:
            require(next(rows, None) == event, f"expected {event} in reconnect exercise")

    def disconnect():
        expect("COMMAND DISCONNECT")
        require(next(rows, "").startswith("DOWN reason="), "missing disconnect event")
        expect("END PASS", "COMMAND ID")
        require(" linked=0 " in next(rows, ""), "console did not confirm disconnect")
        expect("END PASS")

    def read(armed):
        line = next(rows, "")
        require(READ.fullmatch(line) and " revision=5 limit=1000 " in line and f" armed={armed} " in line,
                "reconnect changed the limit or armed the wrong read")

    disconnect()
    expect("COMMAND SET 1500", "FAIL stage=offline status=7", "END FAIL", "COMMAND CONNECT")
    read(armed=0)
    expect("CONNECTED target=RoomAir", "END PASS", "COMMAND SET 1500", "SET needs=READ", "END FAIL")
    expect("COMMAND READ")
    read(armed=1)
    expect("END PASS")
    disconnect()
    require(next(rows, None) is None, "unexpected activity after disconnect")


def bracketed(monitor, console):
    # The GATT response has no sample sequence. Use the most recent monitor USB
    # row on each side of the command to check consistency, never exact identity.
    values = {int(r[1]): r[3] for line in monitor if (r := SAMPLE.fullmatch(line))}
    start = reading = None
    intervals = []
    for line in console:
        if row := re.fullmatch(r"BEFORE seq=(\d+)", line):
            require(start is None, "nested read interval")
            start = int(row[1])
        elif start is not None and READ.fullmatch(line) and " armed=1 " in line:
            require(reading is None, "multiple reads in a bracket")
            reading = dict(field.split("=") for field in line.split()[1:])
        elif row := re.fullmatch(r"AFTER seq=(\d+)", line):
            end = int(row[1])
            require(start in values and end in values and start <= end, "bad monitor window")
            if reading:
                require(reading["limit"] == "1000" and reading["revision"] == "5" and
                        reading["fault"] == "0" and reading["ppm"] in
                        {values[n] for n in range(start, end + 1)}, "BLE read outside its monitor window")
                intervals.append((start, end))
            start = reading = None
    require(start is None and intervals, "missing or unfinished bracket")
    return dict(reads=len(intervals), first=intervals[0][0], last=intervals[-1][1],
                spanning_conversion=sum(lo != hi for lo, hi in intervals))
