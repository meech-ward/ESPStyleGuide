"""Explicit, persistent radio settings for the two dedicated VER1 lab boards."""
import argparse
from contextlib import ExitStack
import re
import secrets

from trial import attach, confirm, profile, query, record, relay, require, reset, set_value


def network(p):
    # A private readback. Never print the radio's identifiers.
    return query(p, "SSID?", rb"\+SSID:([ -~]{0,32})")


def configure(ports, action):
    for p in ports.values():
        require(query(p, "VERSION=?", rb"\+VERSION:([^\r\n]+)") == "v1.6.4.3-28977, app:0",
                "Unverified firmware")
        require(query(p, "CHAN_LIST?", rb"\+CHAN_LIST:([0-9,]+)") == "9080,9160,9240", "Check channels")
        require(query(p, "BSS_BW?", rb"\+BSS_BW:([0-9]+MHz)") == "2MHz", "Check bandwidth")
        require(query(p, "KEYMGMT?", rb"\+KEYMGMT:([A-Za-z-]+)") == "WPA-PSK", "Check security")
    if action == "new":
        for p in ports.values():
            require(query(p, "MODE?", rb"\+MODE:(sta|ap)") == "sta", "Start with two stations")
            require(not network(p), "Radio already configured")
        for p in ports.values():
            set_value(p, "SYSDBG", "LMAC,0")
            set_value(p, "SYSDBG", "WNB,0")
            set_value(p, "TXPOWER", "6")
        profile(ports)
        key, name = secrets.token_hex(32), "bench" + secrets.token_hex(5)
        for p in ports.values():
            set_value(p, "PSK", key)
        for p in ports.values():
            set_value(p, "SSID", name)
            require(network(p) == name, "Network readback failed")
    else:
        profile(ports)
        name = network(ports["ap"])
        require(re.fullmatch("bench[0-9a-f]{10}", name) and network(ports["sta"]) == name,
                "Select the existing lab pair")
    if action in ("new", "resume"):
        require(query(ports["sta"], "MODE?", rb"\+MODE:(sta|ap)") == "sta", "Check STA role")
        set_value(ports["ap"], "MODE", "AP")
    else:
        confirm(ports)
        mcs = "0" if action == "fixed" else "255"
        for p in ports.values():
            set_value(p, "TX_MCS", mcs)
            require(query(p, "TX_MCS?", rb"\+TX_MCS:([0-9]+)") == mcs, "Rate readback failed")
    confirm(ports)
    profile(ports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap")
    parser.add_argument("sta")
    parser.add_argument("elf")
    parser.add_argument("--write-us-bench", required=True, choices=("new", "resume", "fixed", "auto"))
    args = parser.parse_args()
    require(args.ap != args.sta and re.fullmatch("[0-9a-f]{64}", args.elf), "Check selectors and firmware")
    with ExitStack() as stack:
        ports = {role: attach(getattr(args, role), stack) for role in ("ap", "sta")}
        reset(ports, args.elf)
        try:
            relay(ports)
            configure(ports, args.write_us_bench)
        finally:
            reset(ports, args.elf)
        record("pair idle")


if __name__ == "__main__":
    main()
