"""Inspect the C6 applications, optionally comparing an independent workspace."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import os


def check(root, app, binary, other, suffix=""):
    directory = Path("Examples") / app / (".build/esp32c6" + suffix)
    data = {}
    for extension in ("elf", "bin"):
        path = directory / f"{binary}.{extension}"
        payload = (root / path).read_bytes()
        if os.fsencode(root / "Examples") in payload:
            raise ValueError(f"Embedded checkout path in {path}")
        if other and payload != (other / path).read_bytes():
            raise ValueError(f"Different bytes after relocation in {path}")
        data[extension] = payload
    # Same app descriptor layout as Examples/Bench/bench.py.
    digest = sha256(data["elf"]).digest()
    if data["bin"][176:208] != digest:
        raise ValueError(f"Application and ELF disagree for {app}")
    print(f'{app}{suffix} bytes={len(data["bin"])} elf={digest.hex()} bin={sha256(data["bin"]).hexdigest()}')


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="second independently built workspace root")
    parser.add_argument("--profiles", action="store_true", help="include light timing and sign builds")
    args = parser.parse_args()
    here = Path(__file__).resolve().parents[2]
    if args.compare and args.compare.resolve() == here:
        parser.error("Choose a different checkout")
    check(here, "SocketClient", "socket_client", args.compare)
    check(here, "ConnectedLight", "connected_light", args.compare)
    if args.profiles:
        for suffix in ("-timing", "-sign"):
            check(here, "ConnectedLight", "connected_light", args.compare, suffix)
