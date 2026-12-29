"""Check the event assertions without relying on the saved byte digests."""
import re

import replay


def rejected(name, board, peer):
    try:
        replay.checked(name, board, peer)
    except ValueError:
        return
    raise AssertionError(f"{name} accepted damaged evidence")


def test(name):
    original = replay.archived(name)
    replay.checked(name, *original)
    count = 0
    for index, text in enumerate(original):
        lines = text.splitlines(keepends=True)
        for i, line in enumerate(lines):
            for replacement in ([], [line, line]):
                inputs = list(original)
                inputs[index] = "".join(lines[:i] + replacement + lines[i+1:])
                rejected(name, *inputs)
                count += 1
    board, peer = original
    for before, after in (("replies=7 ", "replies=6 "), ("reason=size", "reason=close"),
                          ("delay_ms=500 ", "delay_ms=50 "), ("stack=4848", "stack=0")):
        if before not in board:
            raise AssertionError("missing test input")
        rejected(name, board.replace(before, after, 1), peer)
        count += 1
    for fatal in ("Rebooting...", "ESP_ERROR_CHECK failed: esp_err_t 0x105",
                  "abort() was called at PC 0x42001234", "assert failed: vTaskDelay",
                  "Brownout detector was triggered", "E (50000) task_wdt: Task watchdog got triggered."):
        rejected(name, board.replace("WS connected", fatal + "\nWS connected", 1), peer)
        count += 1
    stripped = "".join(row for row in board.splitlines(keepends=True)
                       if not row.startswith("E (") or "Sec-WebSocket-Accept" in row)
    rejected(name, stripped, peer)
    for value in (1, 400, 999999, replay.RETRIES[name][0] + 1):
        rejected(name, board, re.sub(r"observed_ms=\d+", f"observed_ms={value}", peer, count=1))
        count += 1
    # Numeric edits to the final observation leave all other events intact.
    for key in ("minimum", "largest", "stack"):
        before, after = peer.rsplit(key + "=", 1)
        rejected(name, board, before + key + "=" + re.sub(r"^\d+", "1", after))
        count += 1
    if name == "steady":
        rejected(name, board, peer.replace("INFO session=42 heap=315856", "INFO session=42 heap=315644"))
        rejected(name, board.replace("15044", "15544", 1), peer)
        count += 2
    return count + 1


def test_idle():
    rows = (replay.HERE / "idle.txt").read_text().splitlines()
    for bad in (rows[:-1], rows + rows[-1:], rows[:1] + rows[:0:-1],
                rows[:2] + [rows[-1].replace("3156", "1")],
                rows[:2] + [rows[-1].replace("320748", "320749")]):
        try:
            replay.idle_capture("\n".join(bad))
        except ValueError:
            continue
        raise AssertionError("accepted changed idle observations")
    return 5


if __name__ == "__main__":
    print("SocketClient replay rejected", test_idle() + sum(test(name) for name in replay.ROUNDS), "changed logs.")
