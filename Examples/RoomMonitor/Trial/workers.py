"""Reconcile the loaded drop and per-attempt trial rows through each idle snapshot."""
from collections import Counter, defaultdict

from export import RETRY, SERVER
from report import SAMPLE, require, stats
from Archive.reconcile import FINISH


def loaded_drop(monitor):
    require(monitor.count("WIFI drop=ESP_OK") == 1 and monitor.count("WIFI lease") == 2,
            "expected one deliberate drop and two leases")
    offered, done, retired = set(), set(), []
    outstanding = None
    resumed = None
    leased = False
    for line in monitor:
        if row := SAMPLE.fullmatch(line):
            if row[9] == "queued":
                offered.add(int(row[1]))
        elif line.startswith("WIFI disconnected "):
            require(outstanding is None and offered - done, "no backlog at a single disconnect")
            outstanding = sorted(offered - done)
        elif outstanding and line == "WIFI lease":
            leased = True
        elif row := FINISH.fullmatch(line):
            seq = int(row[1])
            done.add(seq)
            if row[2] == "retired":
                require(outstanding and seq in outstanding, "retirement outside interruption")
                retired.append(seq)
            if leased and row[2] == "ack" and resumed is None:
                resumed = seq
    require(retired == outstanding and resumed, "expected retirement and recovery")
    return dict(outstanding_at_disconnect=outstanding, retired=retired, first_ack_after_lease=resumed)


def effects(server, prefix):
    events = defaultdict(list)
    previous = 0
    for line in server:
        row = SERVER.fullmatch(line)
        require(row and row[1] == prefix["boot"] and 0 < int(row[2]) <= prefix["conversions"],
                "wrong receiver row, boot or interval")
        seq = int(row[2])
        require(seq >= previous, "out-of-order receiver event")
        events[seq].append(row[3])
        previous = seq
    # Reconciliation already established that each ACK has a matching receiver
    # row and that every stored payload matches the original USB conversion.
    return events


def worker_summary(name, monitor, server, prefix):
    events = effects(server, prefix)
    jobs, attempts = {}, {}
    for line in monitor:
        if row := FINISH.fullmatch(line):
            if int(row[1]) <= prefix["conversions"]:
                jobs[int(row[1])] = (row[2], int(row[3]))
        elif line.startswith("RETRY "):
            row = RETRY.fullmatch(line)
            require(row, "bad attempt diagnostic")
            seq = int(row[1])
            if seq <= prefix["conversions"]:
                require(seq not in attempts, "duplicate attempt diagnostic")
                attempts[seq] = row

    require(events.keys() <= jobs.keys(), "receiver saw unoffered work")
    stored = set()
    busy = []
    repeats = []
    for seq, outcomes in events.items():
        require(outcomes in (["stored"], ["stored", "repeat"], ["busy"], ["busy", "stored"]),
                f"unexpected receiver history for {seq}")
        if "stored" in outcomes:
            stored.add(seq)
        if "busy" in outcomes:
            busy.append(seq)
        if "repeat" in outcomes:
            repeats.append(seq)
    require(stored == jobs.keys() - set(prefix["unconfirmed_absent"]), "receiver events disagree with SQLite")
    summary = dict(busy=busy, repeated=repeats)
    if name in ("backlog", "reload"):
        require(not attempts and repeats == prefix["stored_without_ack"], "unexpected original worker history")
        summary.update(loaded_drop(monitor))
        require(summary["retired"] == prefix["unconfirmed_absent"], "unexpected storage for retired work")
        return summary

    if name == "outage":
        require(prefix["unconfirmed_absent"] == list(range(7, 14)), "wrong offline storage window")
    require(list(attempts) == list(jobs), "missing or disordered attempt log")
    first_results = Counter()
    retried, skipped, waiting_us, initial_us, second_us = [], [], [], [], []
    for seq, row in attempts.items():
        wait, first, waiting, delay, second = map(int, (row[2], row[3], row[5], row[6], row[7]))
        initial, outcome = row[4], row[8]
        result, total = jobs[seq]
        require(outcome == result and first > 0 and first + delay + second <= total and waiting <= 4,
                f"attempts contradict terminal result for {seq}")
        eligible = initial in ("transport", "busy")
        retry = eligible and not (name.startswith("empty-") and waiting)
        require(bool(second) == bool(delay) == retry, f"wrong retry decision at {seq}")
        if retry:
            retried.append(seq)
            second_us.append(second)
        else:
            require(initial == outcome, f"outcome changed without a retry at {seq}")
            if eligible:
                skipped.append(seq)
        if name.endswith("-busy") and seq <= 12:
            require(initial == "busy" and events[seq] == (["busy", "stored"] if retry else ["busy"]),
                    f"expected refusal before commit at {seq}")
        if name.endswith("-slow") and seq <= 12:
            require(initial == "transport" and events[seq] == (["stored", "repeat"] if retry else ["stored"]),
                    f"expected delayed receipt after commit at {seq}")
        if name == "outage" and 7 <= seq <= 13:
            require(initial == outcome == "transport" and retry and not waiting,
                    f"expected two failed attempts with no waiting work at {seq}")
        first_results[initial] += 1
        initial_us.append(first)
        waiting_us.append(wait)
    require(len(retried) == prefix["retries"], "retry count differs from the monitor")
    summary.update(first_results=dict(first_results), retried=retried, skipped=skipped,
                   wait_us=stats(waiting_us), first_us=stats(initial_us), second_us=stats(second_us))
    return summary
