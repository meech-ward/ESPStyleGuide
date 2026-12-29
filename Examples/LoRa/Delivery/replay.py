"""Verify each LoRa receipt, durable checkpoint and post-reset inspection."""
import argparse
from pathlib import Path
import re


CHIPS = ("esp32c6", "esp32s3")
MODES = ("clean", "rx", "tx", "both")


def block(path, phase, side, mode, chip, elf, bits, run):
    rows = iter(path.read_text(encoding="ascii").removesuffix("\n").split("\n"))

    def expect(pattern, bounds=None):
        match = re.fullmatch("RCP " + pattern, next(rows, ""))
        if not match or (bounds and not bounds[0] <= int(match[1]) <= bounds[1]):
            raise ValueError(f"{path.name} expected {pattern}")
        return match

    def state(done):
        if side == "tx":
            expect(f"state first={done + 1} used={8 - done}")
        else:
            expect(f"state last={done} sum={bits[:done].count('1')}")

    def finish(cut=None):
        if cut:
            expect(f"cut after={cut} id=4")
        else:
            expect(r"end stack=([1-9][0-9]{0,3})", (1, 4096))
        if next(rows, None) is not None:
            raise ValueError(f"{path.name} has extra rows")
        return run

    expect(f"ready chip={chip} elf={elf}")
    action = phase.upper()
    if phase == "first":
        action = "CUT" if mode in (side, "both") else "SEED"
    payload = " " + bits if phase == "first" and side == "tx" else ""
    current = expect(rf"begin {side.upper()} {action} ([0-9a-f]{{8}}){payload}")[1]
    if current == "00000000" or (run is not None and current != run):
        raise ValueError(f"{path.name} has an invalid or different run")
    run = current

    if phase == "inspect":
        state(8)
        return finish()
    interrupted = phase == "first" and mode != "clean"
    if side == "tx":
        state(0 if phase == "first" else 3)
        if phase == "first":
            expect("overflow refused=1")
        # A receipt can precede the commit that removes the queued value.
        last_ack = (4 if mode == "tx" else 3) if interrupted else 8
        for i in range(1 if phase == "first" else 4, last_ack + 1):
            expect(rf"ack id={i} value={bits[i - 1]} ms=([1-9][0-9]{{1,2}})", (50, 680))
        if interrupted:
            if mode == "tx":
                return finish("ack")
            for attempt in range(1, 2 if mode == "both" else 4):
                expect(rf"missed id=4 try={attempt} ms=([1-9][0-9]{{2}})", (400, 800))
            if mode == "both":
                return finish("miss")
            state(3)
        else:
            state(8)
    else:
        state(0 if phase == "first" else 4)
        for i in range(1 if phase == "first" else 4, 5 if interrupted else 9):
            event = "repeat" if phase == "resume" and i == 4 else "apply"
            expect(f"{event} id={i} value={bits[i - 1]} sum={bits[:i].count('1')}")
        if interrupted and mode in ("rx", "both"):
            return finish("commit")
        state(4 if interrupted else 8)
    return finish()


def verify(folder: Path, mode: str, tx_chip: str, tx_elf: str, rx_elf: str, bits: str) -> None:
    if mode not in MODES or tx_chip not in CHIPS or not re.fullmatch("[01]{8}", bits):
        raise ValueError("Expected a known mode, sender chip and eight bits")
    if tx_elf == rx_elf or not all(re.fullmatch("[0-9a-f]{64}", elf) for elf in (tx_elf, rx_elf)):
        raise ValueError("Supply both distinct ELF SHA-256 digests")
    rx_chip = "esp32s3" if tx_chip == "esp32c6" else "esp32c6"
    boards = (("tx", tx_chip, tx_elf), ("rx", rx_chip, rx_elf))
    phases = ("first", "inspect") if mode == "clean" else ("first", "resume", "inspect")
    names = {f"{phase}-{side}.txt" for phase in phases for side, _, _ in boards}
    if {path.name for path in folder.glob("*.txt")} != names:
        raise ValueError("Missing or unexpected transcript")
    # A cut row records intent. The following boot reports the reset cause.
    expected = "".join(f"{side} RCP restarted reason=software\n"
                       for side in ("rx", "tx") if mode in (side, "both"))
    try:
        restarts = (folder / "restarts.log").read_bytes()
    except OSError as error:
        raise ValueError("Cannot read restarts.log") from error
    if restarts != expected.encode("ascii"):
        raise ValueError("Unexpected software restart record")
    run = None
    for phase in phases:
        for side, chip, elf in boards:
            path = folder / f"{phase}-{side}.txt"
            try:
                run = block(path, phase, side, mode, chip, elf, bits, run)
            except OSError as error:
                raise ValueError(f"Cannot read {path.name}") from error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--tx-chip", required=True, choices=CHIPS)
    parser.add_argument("--tx-elf", required=True)
    parser.add_argument("--rx-elf", required=True)
    parser.add_argument("--bits", required=True)
    args = parser.parse_args()
    try:
        verify(args.folder, args.mode, args.tx_chip, args.tx_elf, args.rx_elf, args.bits)
    except ValueError as error:
        parser.error(str(error))
    print(f"LoRa delivery {args.mode} passed")
