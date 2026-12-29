"""Check the complete tagged.sh output offline using the live runner's validators."""
import argparse
from pathlib import Path
import re
from statistics import median

from run_pair import check_tcp, check_udp, require


ISOLATED = "".join(
    f"Isolated 192.0.2.{a} -> 192.0.2.{b}: ARP failed, no peer entry or ping reply.\n"
    for a, b in ((1, 2), (2, 1))
)


def check(text, case):
    if case == "isolated":
        require(text == ISOLATED, "Expected both isolation checks in order")
        return "Both ARP checks failed to resolve the peer as expected"
    if case == "virtual":
        require(text.startswith(ISOLATED) and text.endswith(ISOLATED), "Missing isolation before or after")
        text = text[len(ISOLATED):-len(ISOLATED)]
    else:
        require(case == "pair", "Unknown case")

    # run_pair prints each sender first, then its receiver, first UDP then TCP.
    replies, marker, rest = text.partition("UDP READY\n")
    require(marker, "Missing UDP listener")
    echoes, marker, tcp = rest.partition("TCP END ")
    require(marker, "Missing TCP result")
    check_udp("UDP READY\n" + echoes, replies)
    sender, newline, receiver = (marker + tcp).partition("\n")
    check_tcp(receiver, sender + newline)
    rtt = [int(v) for v in re.findall(r"elapsed_us=([0-9]+)", replies)]
    return (f"UDP 20/20 median {median(rtt):g} us max {max(rtt)} us, "
            f"TCP 262144 bytes confirmed by both ends")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("isolated", "pair", "virtual"))
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        print(check(args.capture.read_bytes().decode("ascii"), args.case))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Replay failed: {error}\n")


if __name__ == "__main__":
    main()
