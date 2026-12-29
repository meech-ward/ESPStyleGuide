#!/usr/bin/env python3
"""Explicit, one-board-at-a-time operations on a Linux USB host over SSH."""

import argparse
import hashlib
import io
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

PROFILES = {"c6": ("esp32c6", "4MB"), "plus": ("esp32s3", "16MB"),
            "sense": ("esp32s3", "8MB"), "thalow": ("esp32s3", "16MB")}


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_root(app, path):
    # These teaching fixtures each embed exactly one public PEM as text.
    # mbedTLS also contains isolated BEGIN and END labels in its parser.
    pattern = rb"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----"
    root = path.read_bytes().replace(b"\r\n", b"\n").removesuffix(b"\n")
    require(re.fullmatch(pattern, root), "Expected one public PEM certificate")
    require(re.findall(pattern, app) == [root], "Embedded certificate differs from the selected test CA")


def image(directory, profile, ca=None):
    chip, size = PROFILES[profile]
    manifest = json.loads((directory / "flasher_args.json").read_text())
    require(manifest["extra_esptool_args"]["chip"] == chip, "Wrong chip for board")
    require(manifest["flash_settings"]["flash_size"] == size, "Wrong flash capacity for board")
    args = manifest["write_flash_args"]
    require(args == ["--flash-mode", "dio", "--flash-size", size, "--flash-freq", "40m"],
            "Expected bench DIO/40 MHz flash settings")
    parts = manifest["flash_files"]
    require(set(parts) == {"0x0", "0x8000", "0x10000"}, "Unexpected partition layout")
    files = {}
    for offset, relative in parts.items():
        path = (directory / relative).resolve()
        require(directory.resolve() in path.parents, "Image outside build")
        files[offset] = path.read_bytes()
    # The ELF digest excludes the flash header. Check both binaries even
    # when two profiles produce identical ELFs (the S3 USB starter does).
    size_byte = {"4MB": 0x20, "8MB": 0x30, "16MB": 0x40}[size]
    chip_id = {"esp32s3": 9, "esp32c6": 13}[chip]
    for offset in ("0x0", "0x10000"):
        header = files[offset][:24]
        require(len(header) == 24 and header[0] == 0xe9 and header[2:4] == bytes([2, size_byte])
                and int.from_bytes(header[12:14], "little") == chip_id,
                f"Unexpected chip or flash header at {offset}")
    app = files["0x10000"]
    # esp_app_desc_t immediately follows the first segment header.
    require(app[32:36] == bytes.fromhex("3254cdab"), "Missing application descriptor")
    elf = (directory / parts["0x10000"]).with_suffix(".elf")
    require(app[176:208].hex() == digest(elf.read_bytes()), "ELF and application disagree")
    if ca is not None or (directory / "ca.pem").is_file():
        verify_root(app, ca if ca is not None else directory / "ca.pem")
    return {"elf": app[176:208].hex(), "args": args,
            "parts": {key: [len(data), digest(data)] for key, data in files.items()}}, files


def devices():
    from serial.tools.list_ports import comports
    for port in comports():
        if (port.vid, port.pid) == (0x303a, 0x1001) and port.serial_number:
            tag = digest(port.serial_number.lower().encode())[:16]
            yield tag, Path(port.device)


def locate(tag):
    matches = [node for key, node in devices() if key == tag]
    require(len(matches) == 1, "Board absent or ambiguous")
    links = [p for p in Path("/dev/serial/by-id").glob("usb-*") if p.resolve() == matches[0]]
    require(len(links) == 1, "Expected a single persistent USB link")
    return links[0]


def run_tool(request, *args):
    chip, size = PROFILES[request["profile"]]
    path = locate(request["id"])
    # T-Halow units can have an automatic RF test in the ESP application.
    # Leave that host in download mode between identification and flashing.
    after = ["--after", "no-reset"] if request["profile"] == "thalow" and args[0] == "flash-id" else []
    result = subprocess.run([sys.executable, "-m", "esptool", "--chip", chip, "--port",
                             str(path), "--baud", "460800", *after, *args], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=90)
    clean = re.sub(r"(?i)(?:[0-9a-f]{2}:){5,7}[0-9a-f]{2}", "<id>", result.stdout)
    clean = clean.replace(str(path), "<board>")
    if result.returncode:
        raise SystemExit(clean[-1200:])
    for line in clean.splitlines():
        if line.startswith(("Chip type:", "Detected flash size:", "Hash of data verified",
                            "Hard resetting", "Warning:")):
            print(line, flush=True)
    if args[0] == "flash-id":
        require(re.search(r"^Detected flash size:\s+" + size + r"\s*$", clean, re.M),
                "Physical flash size mismatch")


def flash(request, source):
    build = request["build"]
    with tempfile.TemporaryDirectory() as folder:
        argv = []
        for offset, (length, checksum) in build["parts"].items():
            data = source.read(length)
            require(len(data) == length and digest(data) == checksum, "Damaged transfer")
            dest = Path(folder) / (offset + ".bin")
            dest.write_bytes(data)
            argv.extend([offset, str(dest)])
        run_tool(request, "flash-id")
        time.sleep(1)
        run_tool(request, "write-flash", *build["args"], *argv)
        print("FLASH verified elf=" + build["elf"], flush=True)


def serial_lines(port, deadline):
    pending = b""
    while time.monotonic() < deadline:
        pending += port.read_until(size=4096)
        if not pending.endswith(b"\n"):
            require(len(pending) < 16384, "Oversized console line")
            continue
        yield pending.rstrip(b"\r\n").decode("ascii", "replace")
        pending = b""


def send_join(port, request, source, line):
    require(line.endswith(" elf=" + request["build"]["elf"]), "Wrong running firmware")
    key = source.readline(66).removesuffix(b"\n")
    require(8 <= len(key) <= 63 and not {0, 10, 13}.intersection(key),
            "Expected an 8–63 byte passphrase from stdin")
    port.write(b"\nJOIN " + request["ssid"].encode() + b"\t" + key + b"\n")


# Room Monitor can sample while the station waits for provisioning. Preserve
# those rows through the join without forwarding arbitrary device output.
ARCHIVE_RESULT = r"(?:ack|setup|certificate|transport|busy|refused|bad_reply|retired)"
JOURNAL = re.compile(
    r"STORE ready depth=\d+ capacity=\d+|STORE error=\d+"
    r"|STORE rejected boot=[a-f0-9]{16} seq=\d+ reason=full"
    r"|STORE (?P<event>saved|released) boot=(?P<boot>[a-f0-9]{16}) seq=(?P<seq>\d+) "
    r"depth=(?P<depth>\d+) us=\d+ stack=\d+"
    r"|RETRY boot=[a-f0-9]{16} seq=\d+ waited_us=\d+"
    rf"|SEND boot=[a-f0-9]{{16}} seq=\d+ result={ARCHIVE_RESULT} us=\d+ stack=\d+")
ROOM_ROW = re.compile(
    r"ROOM seq=(?P<sample>\d+) ms=\d+ ppm=\d+ temp_mc=-?\d+ rh_milli=\d+ rev=\d+ limit=-?\d+ streak=\d+ "
    r"archive=(?P<offer>queued|full|no_source|unavailable|changed) stack=\d+ minimum=\d+"
    r"|ROOM (?:fault=-?\d+ retry_ms=\d+|invalid conversion=-?\d+|(?:sampler|archive|BLE) unavailable=-?\d+)"
    rf"|ARCHIVE seq=(?P<job>\d+) result=(?P<result>{ARCHIVE_RESULT}) "
    r"us=\d+ minimum=\d+ stack=\d+"
    r"|ARCHIVE open tls=-?\d+ flags=-?\d+"
    rf"|RETRY seq=\d+ wait_us=\d+ first_us=\d+ first={ARCHIVE_RESULT} waiting=\d+ "
    rf"backoff_us=\d+ second_us=\d+ result={ARCHIVE_RESULT}"
    r"|BLE (?:connected|down reason=\d+|reset reason=-?\d+|edit att=\d+ service_us=\d+(?: stack=\d+)?)"
    r"|WEB edit result=(?:saved|rejected|conflict|busy|failed|uncertain) service_us=\d+"
    r"|WIFI status=ESP_OK rssi=-?\d+ heap=\d+ stack=\d+"
    r"|WIFI (?:ip=\d+\.\d+\.\d+\.\d+|disconnected reason=\d+(?: rssi=-?\d+)?)")


def capture_room(port, request, source, lines, *, observe=None, wait_for_rejections=0):
    # Only the deliberate full-ring trial accepts a rejected offer.
    rejected = 0
    elf = request["build"]["elf"]
    stage = "USB reset"
    remaining = request.get("drop_after")
    require_backlog = request.get("require_backlog", False)
    drain_at = request.get("drain_after")
    current_boot = None
    drained = False
    restart_at = request.get("restart_at")
    saved = sampled = False
    queued, finished = set(), set()
    drop_ok = False
    last_receipt = 0
    for line in lines:
        # Buffered application output can survive reset_input_buffer() and
        # even run into the first ROM line. Wait for this C6's reset cause.
        if stage == "USB reset":
            if line.startswith("rst:0x15 (USB_UART_HPSYS),boot:"):
                stage = "boot"
            continue
        require(not line.startswith(("rst:0x", "ESP-ROM:", "Rebooting...")), "Monitor restarted during capture")
        require(not line.startswith(("Guru Meditation Error", "abort() was called", "assert failed:",
                                     "Brownout detector was triggered", "CORRUPT HEAP:")),
                "Monitor fault during capture")
        row = ROOM_ROW.fullmatch(line)
        journal = JOURNAL.fullmatch(line)
        if line.startswith("ROOM boot="):
            require(stage == "boot", "Monitor restarted during capture")
            match = re.fullmatch(r"ROOM boot=([0-9a-f]{16}) storage=-?\d+ station=0 elf=([0-9a-f]{64})", line)
            require(match and int(match[1], 16) and match[2] == elf, "Check monitor boot, station and ELF")
            current_boot = match[1]
            require(current_boot != request.get("previous_boot"), "Expected a distinct boot after restart")
            stage = "clock"
        elif line == "TIME READY":
            require(stage in ("clock", "time confirmation"), "Missing boot or unexpected clock prompt")
            if stage == "clock":
                port.write(f"\nCLOCK {int(time.time())}\n".encode())
                stage = "time confirmation"
            continue
        elif line == "TIME OK":
            require(stage == "time confirmation", "Unexpected clock confirmation")
            stage = "join"
        elif line.startswith("WIFI READY "):
            require(stage in ("join", "HTTP") and line == f"WIFI READY target=esp32c6 app=room_monitor elf={elf}",
                    "Check boot, clock and running firmware")
            if stage == "join":
                send_join(port, request, source, line)
                stage = "HTTP"
            continue
        elif line.startswith("ROOM HTTP "):
            require(stage == "HTTP" and line == "ROOM HTTP status=0 port=80", "Monitor HTTP server unavailable")
            stage = "select"
        elif line == "WIFI source=ok":
            require(stage == "receiver", "Unexpected receiver confirmation")
            stage = "recording"
        elif line == "WIFI drop=ESP_OK" and (remaining == 0 or observe is not None):
            drop_ok = True
        elif line.startswith(("ROOM join failed=", "TIME invalid", "WIFI source=invalid")):
            raise SystemExit(f"Monitor failed during {stage}")
        elif stage == "boot" or not (row or journal):
            continue
        print(line, flush=True)
        if journal and line.startswith("STORE rejected "):
            require(wait_for_rejections, "Storage failure during capture")
            rejected += 1
        if journal and line.startswith("STORE error="):
            raise SystemExit("Storage failure during capture")
        if stage == "select" and rejected >= wait_for_rejections:
            port.write(f"\nSOURCE {request['receiver']}\n".encode())
            stage = "receiver"
        if observe is not None and observe(port, line):
            break
        released = journal and journal["event"] == "released" and journal["boot"] == current_boot
        drained = bool(released and drain_at and int(journal["seq"]) >= drain_at and int(journal["depth"]) == 0)
        if restart_at:
            if journal and journal["event"] == "saved" and journal["boot"] == current_boot:
                saved |= int(journal["seq"]) == restart_at
            if row and row["sample"]:
                sampled |= int(row["sample"]) == restart_at
            if saved and sampled:
                require(stage == "recording" if remaining is None else stage == "rejoin" and drop_ok,
                        f"Unexpected restart stage {stage}")
                return current_boot
        if remaining is None:
            if drained:
                break
            continue
        if require_backlog and row:
            # A fast worker can log completion before the sampler logs its offer.
            if row["offer"] == "queued":
                queued.add(int(row["sample"]))
            if row["job"]:
                finished.add(int(row["job"]))
        ack = released or (row and row["result"] == "ack")
        if ack:
            seq = int(journal["seq"] if released else row["job"])
            require(seq > last_receipt, "Repeated or reordered receipt")
            last_receipt = seq
        if stage == "recording" and ack:
            remaining -= 1
            if not remaining:
                port.write(b"\nHOLD\n" if request.get("hold") else b"\nDROP\n")
                stage = "disconnect"
        elif stage == "disconnect" and line.startswith("WIFI disconnected "):
            require(not require_backlog or queued - finished, "No outstanding upload at disconnect")
            stage = "rejoin"
        elif stage == "rejoin" and line.startswith("WIFI ip="):
            stage = "receipt after rejoin"
        elif stage == "receipt after rejoin" and ack:
            stage = "recovered"
        if drained:
            break
    require(not restart_at, "Did not reach requested save before restart")
    require(not drain_at or drained, "Missing durable release with empty outbox")
    if remaining is None:
        require(stage == "recording", f"Monitor deadline expired during {stage}")
    else:
        require(stage == "recovered" and drop_ok, f"Missing DROP or recovery evidence during {stage}")


def usb_reset(port, *, pulse_s=.18):
    # Native USB Serial/JTAG. Open the reader before reboot to catch
    # the first application row. Do not discard bytes after release.
    port.reset_input_buffer()
    port.dtr = False
    port.rts = True
    try:
        time.sleep(pulse_s)
    finally:
        port.rts = False


def console(request, source):
    import serial
    joining = request["action"] == "join"
    provisioned = False
    deadline = time.monotonic() + request["seconds"]
    with serial.Serial(str(locate(request["id"])), 115200, timeout=.25,
                       write_timeout=2, exclusive=True) as port:
        if request.get("reset"):
            usb_reset(port)
        if request.get("send"):
            time.sleep(.2)
            port.reset_input_buffer()
            port.write(b"\n" + request["send"].encode() + b"\n")
        lines = serial_lines(port, deadline)
        if request["action"] == "room":
            if request.get("restart_at"):
                # Retain the private join line in memory for the second boot only.
                source = io.BytesIO(source.readline(66))
                first = capture_room(port, dict(request, drain_after=None), source, lines)
                time.sleep(1.6)  # Within the receiver's optional four-second pause after commit.
                usb_reset(port)
                source.seek(0)
                request = dict(request, restart_at=None, previous_boot=first, drop_after=None, hold=False)
                lines = serial_lines(port, deadline)
            return capture_room(port, request, source, lines)
        for line in lines:
            if joining:
                # Never print back input or unfiltered logs while provisioning.
                if not provisioned and line.startswith("WIFI READY "):
                    send_join(port, request, source, line)
                    provisioned = True
                if provisioned and re.fullmatch(r"WIFI ip=\d+\.\d+\.\d+\.\d+", line):
                    print(line, flush=True)
                    return
                if re.fullmatch(r"WIFI (?:disconnected reason=\d+(?: rssi=-?\d+)?|scan_empty|"
                                r"scan_error=-?\d+|scan_channel=\d+ rssi=-?\d+)", line):
                    print(line, flush=True)
            else:
                if line:
                    print(line, flush=True)
                if request.get("until") and re.search(request["until"], line):
                    return
    require(not joining and not request.get("until"), "Console deadline expired")


def remote():
    import fcntl
    source = sys.stdin.buffer
    request = json.loads(source.readline())
    action = request["action"]
    if action == "list":
        for tag, device in sorted(devices()):
            print(tag, device, "rw" if os.access(device, os.R_OK | os.W_OK) else "denied")
        return
    tag = request["id"]
    require(re.fullmatch(r"[0-9a-f]{16}", tag), "Expected a board digest")
    with (Path.home() / "esp-bench" / (tag + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == "probe":
            run_tool(request, "flash-id")
        elif action == "flash":
            flash(request, source)
        elif action in ("console", "join", "room"):
            console(request, source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--id", help="16 character digest from list")
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("action", choices=["list", "probe", "flash", "console", "join", "room"])
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("--reset", action="store_true", help="reset once with the console already open")
    parser.add_argument("--send", help="one public serial command, never a credential")
    parser.add_argument("--until", help="regular expression for the final console line")
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--ca", type=Path, help="check the exact public test CA in this HTTPS image")
    parser.add_argument("--ssid", default="iot")
    parser.add_argument("--receiver", type=IPv4Address, help="Room Monitor only, set the Pi archive address")
    parser.add_argument("--drop-after", type=int, help="Room Monitor only, request one Wi-Fi drop after N receipts")
    parser.add_argument("--hold", action="store_true", help="durable profile, defer rejoin for 600 seconds on DROP")
    parser.add_argument("--drain-after", type=int, help="durable profile, stop on empty after releasing this sequence or later")
    parser.add_argument("--restart-at", type=int, help="durable profile, reset after saving this sequence, then drain")
    parser.add_argument("--require-backlog", action="store_true",
                        help="Require a queued upload without a logged result at the requested disconnect")
    args = parser.parse_args()
    require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", args.host), "Invalid SSH destination")
    require(args.action == "list" or (args.id and args.profile), "Select --id and --profile")
    require(args.action == "console" or not (args.send or args.until), "Commands require console")
    require(not args.hold or args.drop_after is not None, "--hold needs --drop-after")
    require(args.drain_after is None or args.action == "room" and args.drain_after > 0,
            "Use room and a positive drain sequence")
    require(args.restart_at is None or args.drain_after and args.restart_at > (args.drop_after or 0),
            "Use --drain-after and a positive restart sequence later than the drop")
    require(args.restart_at or args.drain_after is None or args.drain_after > (args.drop_after or 0),
            "Choose a drain sequence later than the drop")
    require(not args.require_backlog or not (args.hold or args.drain_after), "Backlog check needs the ordinary profile")
    require(not args.require_backlog or args.drop_after is not None, "--require-backlog needs --drop-after")
    if args.action == "room":
        require(args.reset and args.profile == "c6" and args.ca and args.receiver,
                "Room Monitor needs --reset, --profile c6, --ca and --receiver")
        require(args.drop_after is None or args.drop_after > 0, "Choose a positive receipt count")
        require(not (args.receiver.is_multicast or args.receiver.is_unspecified or args.receiver.is_loopback
                     or int(args.receiver) == 0xffffffff), "Expected an individual receiver address")
    else:
        require(args.receiver is None and args.drop_after is None, "--receiver and --drop-after need room")
        require(not args.reset or (args.action == "console" and args.send is None),
                "Reset requires a receive-only console")
    if args.send:
        require(args.send.isprintable() and not args.send.upper().startswith("JOIN "),
                "Use one public line, and the separate join action for credentials")
    if args.until:
        re.compile(args.until)
    require(0 < args.seconds <= 3600, "Set a bounded console deadline")
    request = vars(args).copy()
    del request["directory"]
    del request["ca"]
    if args.receiver:
        request["receiver"] = str(args.receiver)
    require(args.ca is None or args.action in ("flash", "join", "room"), "CA check needs a build directory")
    payload = b""
    if args.action in ("flash", "join", "room"):
        require(args.directory, "Specify a build directory")
        request["build"], files = image(args.directory, args.profile, args.ca)
        if args.action == "room":
            require(files["0x10000"][80:112].split(b"\0", 1)[0] == b"room_monitor",
                    "Expected the Room Monitor image")
        if args.action == "flash":
            payload = b"".join(files.values())
        else:
            require(not sys.stdin.isatty(), "Pipe a private passphrase on stdin")
            require(1 <= len(args.ssid.encode()) <= 32 and args.ssid.isprintable(), "Invalid SSID")
            payload = sys.stdin.buffer.readline(66)
    code = Path(__file__).read_bytes()
    command = ("~/esp-bench/.venv/bin/python -u -c 'import sys; "
               f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"remote\"}})'")
    # The helper runs remotely from stdin, without copying a project or storing secrets.
    packet = code + json.dumps(request).encode() + b"\n" + payload
    result = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=30",
                             args.host, command], input=packet, timeout=args.seconds + 120)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
elif __name__ == "remote":
    remote()
