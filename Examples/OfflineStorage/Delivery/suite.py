"""Require the published trials, the measured firmware and the advertised failure modes."""
from hashlib import sha256
from pathlib import Path
import json
import re

from replay import replay, require, SAMPLE, SEND, SERVER
from check_long import PANEL, panel

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"


def reboot_view(folder, boots, phases):
    raw = (folder / "panel.txt").read_bytes()
    require(sha256(raw).hexdigest() == "1e9c30a71817c76cbc0a3ce5a148d5113ba885d47a0f2aefbf6ca1a2e655e916",
            "changed reboot display rows")
    lines = raw.decode("ascii").splitlines()
    rows = [PANEL.fullmatch(line) for line in lines]
    before, after = (b["boot"] for b in boots)
    require(rows and all(rows), "unrecognized panel state")
    transition = next((i for i, row in enumerate(rows) if row[5] == after), 0)
    require(transition > 0, "expected both monitor boots on the display")
    require(all(row[5] == before for row in rows[:transition]) and
            all(row[5] == after for row in rows[transition:]), "reverted monitor boot")
    require(rows[transition - 1].groups()[:2] == ("OFFLINE", "10") and
            rows[transition].groups()[:2] == ("LIVE", "1"), "expected recovery on new reading 1")
    for boot, phase in zip(boots, phases):
        readings = {int(row[1]): tuple(map(int, row.groups()[2:5])) for line in phase
                    if (row := SAMPLE.fullmatch(line))}
        view = panel(lines, boot["boot"], readings, True)
        require(not view["panel_ids_before"] and not view["panel_ids_after"], "unknown panel reading")


def check_refusals(boots, lines):
    expected = [(b["boot"], seq) for b in boots for seq in range(1, min(12, b["saved"]) + 1)]
    refused = []
    committed = set()
    for line in lines:
        row = SERVER.fullmatch(line)
        require(row, "unexpected receiver event")
        key = row[1], int(row[2])
        if row[3] == "busy":
            require(key not in committed, "refusal after commit")
            refused.append(key)
        else:
            committed.add(key)
    require(refused == expected, "expected one refusal per identity through 12 on each boot")


def check(trial, monitor_elf):
    folder = RESULTS / trial
    result = replay(folder)
    require(result == json.loads((folder / "expected.json").read_text()), f"{trial} changed")
    boots = result["boots"]
    effects = result["receiver"]["effects"]
    phases = [(folder / f"{n:02}.txt").read_text().splitlines() for n in range(1, len(boots) + 1)]
    for boot, rows in zip(boots, phases):
        require(boot["elf"] == monitor_elf and boot["capacity"] == 3969, "unexpected monitor build")
        require(rows.count("WIFI source=ok") == rows.count("TIME OK") == 1, "missing setup")
    require(effects["stored"] == result["readings"] == result["released"], "incomplete history")
    if trial == "long":
        require(effects.get("repeat") == 1 and boots[0]["sends"].get("transport") == 1,
                "missing lost reply")
    elif trial == "interrupted":
        require(result["receiver"]["needs_interrupted_send"] == [[boots[0]["boot"], 3]]
                and boots[1]["recovered"] == 1 and effects.get("repeat") == 1, "missing interrupted PUT")
    elif trial == "restart":
        start = phases[0].index("WIFI drop=ESP_OK")
        require(boots[1]["recovered"] == 6 and not any(line.startswith(("SEND ", "WIFI lease"))
                for line in phases[0][start:]), "missing offline restart")
    elif trial == "recorder":
        failures = [row[2] for line in phases[0] if (row := SEND.fullmatch(line)) and row[3] == "transport"]
        require(len(failures) >= 6 and set(failures) == {"3"} and phases[0].count("WIFI lease") == 1
                and not any(line.startswith("WIFI disconnected") for line in phases[0]),
                "expected recorder loss with an uninterrupted lease")
    elif trial in ("refused", "loaded"):
        check_refusals(boots, (folder / "server.txt").read_text().splitlines())
        if trial == "loaded":
            require(len(boots) == 2 and boots[1]["recovered"] == 4 and
                    result["receiver"]["needs_interrupted_send"] == [[boots[0]["boot"], 7]],
                    "expected restart under load")
            reboot_view(folder, boots, phases)
    print(f"{trial} stored={result['readings']} boots={len(boots)} peak={result['max_depth']} "
          f"completed_retries={result['retries']}")
    return result


def main():
    images = HERE.parents[1] / "RoomMonitor/results/durable-images.txt"
    pattern = r"^  ELF sha256=([0-9a-f]{64})$"
    monitor, display, console = re.findall(pattern, images.read_text(), re.M)
    previous = re.findall(pattern, (RESULTS / "long/images.txt").read_text(), re.M)
    require(previous[0] == monitor and previous[1] != display and previous[2] == console,
            "expected the same monitor and console with a rebuilt panel")
    require(f"elf_sha256={console} " in (RESULTS / "long/console.txt").read_text(), "wrong BLE console")
    seen = set()
    total = 0
    for name in ("long", "interrupted", "restart", "recorder", "refused", "loaded"):
        result = check(name, monitor)
        total += result["readings"]
        for boot in result["boots"]:
            require(boot["boot"] not in seen, "reused boot identity")
            seen.add(boot["boot"])
    print(f"Reconciled {total} conversions across {len(seen)} distinct boots.")


if __name__ == "__main__":
    main()
