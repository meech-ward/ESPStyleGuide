"""Withdraw the dedicated LILYGO AP temporarily. Run on the USB host only."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Uart.trial import attach, confirm, profile, query, record, relay, require, reset, set_value


def withdraw(ports, seconds, elf, lead=0):
    confirm(ports)
    if lead:
        record(f"traffic begin lead_seconds={lead}")
        time.sleep(lead)
        record("withdrawing AP")
    ap = ports["ap"]
    control_ready = False
    try:
        set_value(ap, "MODE", "STA")
        confirm(ports, False)
        start = time.monotonic_ns()
        record(f"offline begin seconds={seconds}")
        # Leave both ESPs at their USB prompts during the hold. Otherwise
        # the relay can forward unsolicited output while nobody is reading.
        # This resets the S3s only. The TX-AH modules keep their roles.
        reset(ports, elf)
        time.sleep(seconds)
        relay(ports)
        confirm(ports, False)
        control_ready = True
        elapsed = (time.monotonic_ns() - start) // 1000
        record(f"offline end us={elapsed}")
    finally:
        # A failed reset of the station can leave the AP at its USB prompt.
        # Only send radio commands after starting a verified relay. Keep
        # the original failure visible even if this cleanup succeeds.
        if not control_ready:
            recovery = {"ap": ap}
            reset(recovery, elf)
            relay(recovery)
        if control_ready or query(ap, "MODE?", rb"\+MODE:(ap|sta)") == "sta":
            set_value(ap, "MODE", "AP")
    confirm(ports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap")
    parser.add_argument("sta")
    parser.add_argument("elf")
    parser.add_argument("--interrupt", action="store_true", required=True,
                        help="Write the AP role twice on an already configured pair")
    parser.add_argument("--seconds", type=int, default=18)
    parser.add_argument("--lead", type=int, default=0, help="seconds for a host to start sending before the cut")
    args = parser.parse_args()
    require(0 <= args.lead <= 30, "Use a lead time of 0 to 30 seconds")
    require(1 <= args.seconds <= 60, "Use 1 to 60 seconds")
    require(args.ap != args.sta and re.fullmatch("[0-9a-f]{64}", args.elf), "Check selectors and image")
    with ExitStack() as stack:
        ports = {role: attach(getattr(args, role), stack) for role in ("ap", "sta")}
        reset(ports, args.elf)
        try:
            relay(ports)
            identities = profile(ports)
            withdraw(ports, args.seconds, args.elf, args.lead)
            require(profile(ports) == identities, "Radio identity changed")
        finally:
            reset(ports, args.elf)
        record("pair idle")


if __name__ == "__main__":
    main()
