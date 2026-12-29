"""Stop one bench C6 and copy only its plaintext outbox. Leave the app stopped."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

# Comparison/results/images.json, shared by Preload and durable Room Monitor.
# Match even the flags, checksum and padding before trusting the offset.
TABLE = "ecab488459719b932ab23bc200a83c758d785387d5840535ec7261430041083c"
SIZE = 0x40000


def read_outbox(port, cmds):
    # Keep one loader connection. A CLI probe followed by a second connection
    # can run the sampler again between checking the table and reading the data.
    with cmds.connect_esp(port=str(port)) as rom:
        if rom.CHIP_NAME != "ESP32-C6":
            raise SystemExit("Expected an ESP32-C6")
        if (rom.secure_download_mode or rom.get_flash_encryption_enabled() is not False or
                rom.get_secure_boot_enabled() != 0):
            raise SystemExit("Expected a plaintext lab device")
        esp = cmds.run_stub(rom)
        cmds.attach_flash(esp)
        if cmds.detect_flash_size(esp) != "4MB":
            raise SystemExit("Expected 4 MB physical flash")
        table = cmds.read_flash(esp, 0x8000, 3072, no_progress=True)
        if sha256(table).hexdigest() != TABLE:
            raise SystemExit("Unexpected partition table")
        data = cmds.read_flash(esp, 0x320000, SIZE, no_progress=True)
        if len(data) != SIZE:
            raise SystemExit("Incomplete outbox")
        return data


def acquire_usb():
    import fcntl
    tag = sys.stdin.buffer.readline().decode("ascii").strip()
    if not re.fullmatch("[0-9a-f]{16}", tag):
        raise SystemExit("Expected a board digest")
    # Bench supplies locate() and uses this lock for every operation.
    with (Path.home() / "esp-bench" / (tag + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        port = locate(tag)
        # Keep port identifiers, loader diagnostics and progress off the wire.
        with open(os.devnull, "w") as quiet, redirect_stdout(quiet), redirect_stderr(quiet):
            from esptool import cmds
            data = read_outbox(port, cmds)
    sys.stdout.buffer.write(sha256(data).digest() + data)


def acquire(host, tag, destination):
    if not re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", host) or not re.fullmatch("[0-9a-f]{16}", tag):
        raise SystemExit("Expected an SSH host and a 16-digit lowercase board digest")
    if os.path.lexists(destination):
        raise SystemExit("Choose a new destination file")
    here = Path(__file__).resolve().parent
    code = (here.parents[1] / "Bench/bench.py").read_bytes() + b"\n" + Path(__file__).read_bytes()
    command = ("~/esp-bench/.venv/bin/python -Bu -c 'import sys; "
               f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"outbox_usb\"}})'")
    with NamedTemporaryFile(dir=destination.parent) as temporary:
        reply = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=30", host, command],
                               input=code + tag.encode() + b"\n", stdout=subprocess.PIPE, timeout=120, check=True)
        checksum, data = reply.stdout[:32], reply.stdout[32:]
        if len(data) != SIZE or checksum != sha256(data).digest():
            raise SystemExit("Incomplete or damaged outbox transfer")
        temporary.write(data)
        temporary.flush()
        os.fsync(temporary.fileno())
        # Publish only the complete file. Refuse a name created during capture.
        os.link(temporary.name, destination)
    print(f"Saved {SIZE} bytes sha256={checksum.hex()}. Reset the C6 explicitly to run the app.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--id", required=True, help="digest from Bench/bench.py list")
    parser.add_argument("--stop", action="store_true", required=True,
                        help="reset into download mode, losing unsaved RAM state")
    parser.add_argument("destination", type=Path, help="new local file on a filesystem supporting hard links")
    args = parser.parse_args()
    try:
        acquire(args.host, args.id, args.destination)
    except (OSError, subprocess.SubprocessError) as failure:
        raise SystemExit(f"Acquisition failed ({type(failure).__name__}). Check the C6 before resuming.") from None


if __name__ == "outbox_usb":
    try:
        acquire_usb()
    except BlockingIOError:
        raise SystemExit("Board busy") from None
    except Exception as failure:
        raise SystemExit(f"USB acquisition failed ({type(failure).__name__})") from None
elif __name__ == "__main__":
    main()
