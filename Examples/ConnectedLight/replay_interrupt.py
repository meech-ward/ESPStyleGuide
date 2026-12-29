"""Cross-check the disconnect trial, starting after the two handoff trials."""
from hashlib import sha256
import json
from statistics import median

from replay import (C6, PEER, RESULTS, ROLES, SENSE, archived, central, expect, numbers, require,
                    resources, sense_resources)


def check(peer, c6, sense):
    prefix = "# same image as first FLASH verified elf="
    pi, board = iter(peer.splitlines()), iter(c6.splitlines())
    hold, separator, reset = sense.partition("END PASS\n")
    ble = iter((hold + separator).splitlines())
    expect(ble, prefix + SENSE)
    times = central(ble, 2, 10, 250, trial="interrupt")
    ble = iter(reset.splitlines())
    expect(ble, "CONNECTED scan_link_us=98440 discovery_us=194288")
    expect(ble, "READ percent=0 on=0 disconnects=3 cutoffs=0 expiries=11 last_age_ms=250")
    expect(ble, "WRITE seq=1 percent=75 bytes=5 att=0 roundtrip_us=73042")
    expect(ble, "READ percent=75 on=1 disconnects=3 cutoffs=0 expiries=11 last_age_ms=250")
    expect(ble, "DROP restarting")
    expect(ble, "rst:0xc (RTC_SW_CPU_RST),boot:0xa (SPI_FAST_FLASH_BOOT)")
    require(sense_resources(ble) == (285952, 285952, 245760, 4432, 3344),
            "changed margins after Sense reset")
    expect(ble, None)

    def state(label, owner, session, percent, drops, expiries, age, minimum=235988):
        data = dict(peer=PEER, owner=owner, session=session, current=int(bool(percent)), percent=percent,
                    on=int(bool(percent)), expiries=expiries, last_ms=age, drops=drops, cutoffs=0,
                    minimum=minimum, http_stack=4424)
        expect(pi, label + " " + json.dumps(data, separators=(",", ":")))

    samples = []

    def end(attempt, session, reason, replies, delay):
        heap, minimum, block, stack = numbers(board,
            f"WS end attempt={attempt} session={session} reason={reason} replies={replies} "
            rf"delay_ms={delay} heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)")
        require(0 < block <= heap and minimum == (235988 if attempt < 26 else 235880)
                and minimum <= heap and stack == 4704, "C6 resources")
        samples.append((heap, minimum, block, stack))

    expect(board, prefix + C6)
    expect(board, "WIFI source=ok")
    expect(pi, "READY")
    expect(board, "WS connected session=5")
    expect(pi, "COMMAND READY FORMAT")
    state("START", "web", 5, 0, 2, 9, 252)
    expect(pi, "COMMAND SET 1 0 APPLIED")
    expect(pi, "HOLD " + PEER)
    expect(board, "LIGHT BLE connected session=3")
    state("LOCAL", "ble", 3, 60, 2, 10, 250)
    expect(pi, "COMMAND SET 2 0 STALE")
    expect(pi, "DROP WIFI NOW")
    expect(board, "WIFI drop=ESP_OK")
    expect(board, "WIFI disconnected reason=8 rssi=-63")
    end(20, 5, "read", 3, 250)
    for i in range(3):
        end(i+21, 5, "connect", 0, 500 << i)
    expect(board, "WIFI ip=<lease>")
    expect(board, "WS connected session=6")
    expect(pi, "COMMAND SET 1 0 STALE")
    state("WIFI_BACK", "ble", 3, 60, 2, 10, 250)
    end(24, 6, "close", 1, 250)
    expect(board, "WS connected session=7")
    expect(board, "LIGHT BLE left session=3")
    state("RELEASE", "idle", 0, 0, 3, 10, 250)
    refused, = numbers(pi, r"REFUSED ([1-9]\d*)")
    require(refused == 47, "changed refusal count")
    expect(pi, "COMMAND SET 1 80 STALE")
    end(25, 7, "close", refused + 1, 250)
    expect(board, "WS connected session=8")
    expect(pi, "COMMAND SET 1 0 APPLIED")
    expect(pi, "DROP BLE " + PEER)
    expect(board, "LIGHT BLE connected session=4")
    state("ABRUPT", "ble", 4, 75, 3, 11, 250)
    expect(pi, "OBSERVED_OFF elapsed_ms=205")
    state("OFF", "ble", 4, 0, 3, 12, 253)
    expect(board, "LIGHT BLE left session=4")
    state("GONE", "idle", 0, 0, 4, 12, 253, 235880)
    expect(pi, "COMMAND SET 2 90 STALE")
    end(26, 8, "close", 2, 250)
    expect(board, "WS connected session=9")
    expect(pi, "COMMAND SET 1 0 APPLIED")
    end(27, 9, "close", 1, 250)
    expect(pi, "PASS Wi-Fi and BLE failures, fresh control")
    expect(pi, None)
    for i in range(6):
        end(28+i, 9, "connect", 0, min(500 << i, 4000))
    expect(board, "WIFI source=ok")
    expect(board, None)
    resources("interrupt", samples, 4424)
    return f"interrupt accepted_60={len(times)} median_us={median(times)} max_us={max(times)} expiry_ms=253"


if __name__ == "__main__":
    logs = archived("interrupt")
    checks = dict(line.split("  ")[::-1] for line in (RESULTS/"interrupt.sha256").read_text().splitlines())
    require(checks == {f"results/interrupt-{role}.txt": sha256(log.encode()).hexdigest()
                       for role, log in zip(ROLES, logs)}, "interrupt recording changed")
    print(check(*logs))
    removed = 0
    for index, log in enumerate(logs):
        rows = log.splitlines(keepends=True)
        for i in range(len(rows)):
            damaged = list(logs)
            damaged[index] = "".join(rows[:i] + rows[i+1:])
            try:
                check(*damaged)
            except ValueError:
                removed += 1
            else:
                raise ValueError(f"accepted deletion in {ROLES[index]} row {i+1}")
    print(f"interrupt rejected {removed} single-row deletions")
