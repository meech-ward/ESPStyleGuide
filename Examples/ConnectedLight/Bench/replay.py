"""Reconcile four live scenarios, four failed observations and the pre-lease BLE capture."""
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median


RESULTS = Path(__file__).resolve().parent / "results"


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Events(deque):
    """Every line must have an explanation, including SDK diagnostics."""

    def take(self):
        require(self, "unexpected end of capture")
        return self.popleft()

    def expect(self, *lines):
        for expected in lines:
            actual = self.take()
            require(actual == expected, f"expected {expected}, saw {actual}")

    def numbers(self, pattern):
        line = self.take()
        m = re.fullmatch(pattern, line)
        require(m, f"expected {pattern}, saw {line}")
        return tuple(map(int, m.groups()))


def split(text, trial):
    """Require a completed request before the next Pi action. HOLD dispatches asynchronously."""
    streams = {role: Events() for role in ("PI", "S3", "C6", "PIERR")}
    rows = text.splitlines()
    terminal = "FAILED fatal board diagnostic" if trial == "sign2" else "CLOSED"
    require(rows and rows[0].endswith(" RELAY READY") and rows[-1].endswith(" RELAY " + terminal),
            "incomplete relay")
    pending = hold = None
    previous = -1
    for index, raw in enumerate(rows):
        m = re.fullmatch(r"(\d+) (PI|S3|C6|RELAY|PIERR) (.+)", raw)
        require(m and previous <= int(m[1]) <= 240000, "malformed relay row or clock")
        previous, role, line = int(m[1]), m[2], m[3]
        if index in (0, len(rows) - 1):
            require(role == "RELAY" and line == ("READY" if not index else terminal), "relay boundary")
            continue
        if role == "RELAY":
            require(line == "OK" and pending == "complete", "early or stray acknowledgement")
            pending = None
            continue
        streams[role].append(line)
        if role == "PI":
            require(not pending, "Pi proceeded without an acknowledgement")
            if line.startswith("USB C6 "):
                pending = "WIFI drop=ESP_OK" if line == "USB C6 DROP" else "WIFI source=ok"
            elif line == "USB S3 WAIT":
                require(hold, "WAIT without a HOLD")
                pending = "complete" if hold == "done" else "END PASS"
                hold = None
            elif line.startswith("USB S3 "):
                require(not hold, "S3 still busy")
                if line.startswith("USB S3 HOLD "):
                    hold, pending = "active", "complete"
                else:
                    pending = "END PASS"
        elif role == "C6" and line in ("WIFI drop=ESP_OK", "WIFI source=ok"):
            if trial in FAILURES and streams["PIERR"] and line == "WIFI source=ok" and not pending:
                continue  # The failed Pi process exited. The relay paused the endpoint.
            if trial == "sign2" and line == "WIFI source=ok" and pending == "failed":
                pending = None
                continue
            require(pending == line, "unexpected Wi-Fi result")
            pending = "complete"
        elif role == "S3":
            require(hold == "active" or pending == "END PASS", "unexpected central response")
            if trial == "sign2" and line == "FAIL stage=readback code=40":
                pending = "failed"
            elif line == "END PASS":
                if hold:
                    hold = "done"
                else:
                    pending = "complete"
    require(not pending and not hold, "uncollected result")
    return streams["PI"], streams["S3"], streams["C6"], streams["PIERR"]


class Trial:
    def __init__(self, text, peer, trial):
        self.peer = peer
        self.pi, self.s3, self.c6, self.errors = split(text, trial)
        self.pi.expect("USB C6 SOURCE")
        if trial in ("sign", "sustain"):
            self.ba_add(0)
        self.c6.expect("WIFI source=ok")
        if trial in ("sign1", "sign2", "hold"):
            self.ba_add()
        self.http = []
        self.timers = {}
        self.ends = []
        self.times = []
        self.hold_us = []
        self.sense = ()
        self.connections = []
        self.attempt = self.web = self.local = self.replies = 0

    def ba_add(self, seq=1):
        self.c6.numbers(r"W \((\d+)\) wifi:<ba-add>idx:0, ifx:0, tid:0, TAHI:<id>, TALO:<id>, "
                        rf"\(ssn:{seq}, win:64, cur_ssn:{seq}\), CONF:0xc0000005")

    def status(self, owner, session, value=None):
        self.pi.expect(f"WS STATUS {owner} {session} {int(value is not None)} {value or 0} {int(bool(value))}")
        self.replies += 1

    def command(self, message):
        self.pi.expect("COMMAND SET " + message)
        self.replies += 1

    def state(self, label, owner, session, value=None, *, expiries=0, age=0, drops=0, cuts=0):
        row = self.pi.take()
        require(row.startswith(label + " "), f"expected {label}, saw {row}")
        data = json.loads(row[len(label)+1:])
        require(isinstance(data, dict), "bad HTTP response")
        low, stack = data.get("minimum"), data.get("http_stack")
        prev_low, prev_stack = self.http[-1] if self.http else (512 * 1024, 6144)
        require(type(low) is int and type(stack) is int and
                0 < low <= prev_low and 0 < stack <= prev_stack, "bad HTTP resource report")
        self.http.append((low, stack))
        expected = dict(peer=self.peer, owner=owner, session=session, current=int(value is not None),
                        percent=value or 0, on=int(bool(value)), expiries=expiries, last_ms=age,
                        drops=drops, cutoffs=cuts, minimum=low, http_stack=stack)
        require(row == label + " " + json.dumps(expected, separators=(",", ":")), f"unexpected {row}")
        return data

    def connect(self):
        self.web += 1
        self.c6.expect(f"WS connected session={self.web}")

    def end(self, reason="close", delay=250):
        self.attempt += 1
        heap, low, block, stack = self.c6.numbers(
            f"WS end attempt={self.attempt} session={self.web} reason={reason} replies={self.replies} "
            rf"delay_ms={delay} heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)")
        require(0 < low <= heap <= 512 * 1024 and 0 < block <= heap and 0 < stack <= 6144,
                "bad socket resources")
        if self.ends:
            require(low <= self.ends[-1][1] and stack <= self.ends[-1][3], "socket minima increased")
        self.ends.append((heap, low, block, stack))
        self.replies = 0

    def link(self, action="LINK"):
        self.local += 1
        self.pi.expect(f"USB S3 {action} {self.peer}")
        self.c6.expect(f"LIGHT BLE connected session={self.local}")
        self.connections.append(self.s3.numbers(r"CONNECTED scan_link_us=([1-9]\d*) discovery_us=([1-9]\d*)"))
        if action == "LINK":
            self.s3.expect("END PASS")

    def write(self, seq, value, status=0, *, interactive=True):
        if interactive:
            self.pi.expect(f"USB S3 WRITE {seq} {value} {status}")
        us, = self.s3.numbers(rf"WRITE seq={seq} percent={value} bytes=5 att={status} roundtrip_us=([1-9]\d*)")
        require(0 < us < 250000, "unexpected response duration in archived trial")
        self.times.append(us)
        if value == 60 and not interactive:
            self.hold_us.append(us)
        if interactive:
            self.s3.expect("END PASS")

    def read(self, value, *, drops=0, cuts=0, expiries=0, age=0, interactive=True):
        if interactive:
            self.pi.expect(f"USB S3 READ {value}")
        self.s3.expect(f"READ percent={value} on={int(bool(value))} disconnects={drops} "
                       f"cutoffs={cuts} expiries={expiries} last_age_ms={age}")
        if interactive:
            self.s3.expect("END PASS")

    def s3_hold(self, *, expiries=0, age=0):
        self.read(0, expiries=expiries, age=age, interactive=False)
        for seq in range(1, 301):
            self.write(seq, 60, interactive=False)
            if seq == 256:
                self.write(255, 0, 128, interactive=False)
                self.write(1, 0, 128, interactive=False)
                self.read(60, expiries=expiries, age=age, interactive=False)
        self.read(60, expiries=expiries, age=age, interactive=False)
        self.write(301, 0, interactive=False)
        self.read(0, expiries=expiries, age=age, interactive=False)
        self.sense = self.s3.numbers(rf"BLE role=central id=sense sdk=v6\.1\.1 elf={S3_ELF} "
                                     r"free=(\d+) min=(\d+) largest=(\d+) "
                                     r"app_stack_left=(\d+) host_stack_left=(\d+)")
        self.s3.expect("END PASS")

    def leave(self):
        self.pi.expect("USB S3 LEAVE")
        self.s3.expect("LEFT", "END PASS")
        self.c6.expect(f"LIGHT BLE left session={self.local}")

    def session(self):
        self.pi.expect(f"WS SESSION {self.web}")
        self.replies += 1

    def delayed(self, message):
        self.pi.expect("DELAYED SET " + message + " EXPIRED")
        self.replies += 1

    def timing(self, label, *, tick, gap=0, last=0, longest=0, edges=0,
               expired_on=0, expired_zero=0, cutoffs=0, writes=0):
        value = dict(tick_gap_us=tick, ble_gap_us=gap, last_on_us=last, longest_on_us=longest,
                     edges=edges, expired_on=expired_on, expired_zero=expired_zero,
                     web_cutoffs=cutoffs, ble_writes=writes)
        self.pi.expect(label + " " + json.dumps(value, separators=(",", ":")))
        self.timers[label] = value

    def failed_connect(self, delay, reason="connect() error: Host is unreachable"):
        self.c6.numbers(r"E \((\d+)\) esp-tls: \[sock=57\] " + re.escape(reason))
        self.c6.numbers(r"E \((\d+)\) transport_base: Failed to open a new connection: 32772")
        self.c6.numbers(r"E \((\d+)\) transport_ws: Error connecting to host <IPv4>:8123")
        self.end("connect", delay)

    def drop(self, rssi=-67):
        self.pi.expect("USB C6 DROP")
        self.c6.expect(f"WIFI disconnected reason=8 rssi={rssi}", "WIFI drop=ESP_OK")
        self.c6.numbers(r"E \((\d+)\) transport_base: tcp_read error, errno=Software caused connection abort")
        self.c6.numbers(r"E \((\d+)\) transport_ws: Error read data\(-2\)")
        self.end("read")
        self.failed_connect(500)
        self.failed_connect(1000)
        self.c6.numbers(r"W \((\d+)\) wifi:\(trc\)band:2G, phymode:3, highestRateIdx:0, "
                        "lowestRateIdx:11, dataSchedTableSize:14")
        self.failed_connect(2000)
        self.c6.expect("WIFI ip=<IPv4>")
        self.ba_add()
        self.connect()

    def finish(self, trial):
        if trial not in FAILURES:
            self.pi.expect("USB C6 PAUSE", "PASS " + trial)
        self.c6.expect("WIFI source=ok")
        for stream in (self.pi, self.s3, self.c6, self.errors):
            require(not stream, f"unexpected tail {list(stream)[:2]}")


def offer(trial):
    trial.connect()
    trial.session()
    trial.status("idle", 0)
    trial.state("START", "idle", 0)
    trial.link()
    trial.status("idle", 0)
    trial.command("1 1 -1 RANGE")
    trial.command("1 1 0 APPLIED")
    trial.state("ZERO", "web", 1, 0)
    trial.write(1, 60, 131)
    trial.status("web", 1, 0)
    trial.command("1 2 40 APPLIED")


def late_read(trial):
    offer(trial)
    trial.pi.expect("USB S3 READ 40")
    trial.s3.expect("READ percent=0 on=0 disconnects=0 cutoffs=0 expiries=1 last_age_ms=504",
                    "FAIL stage=readback code=40")


def sign_start(trial, first):
    offer(trial)
    trial.read(40)
    trial.state("RENEWED", "web", 1, 40)
    trial.command("1 2 90 ORDER")
    trial.state("FREE", "idle", 0, expiries=1, age=first)

    # The denied BLE sequence and the denied web sequence both remain usable.
    trial.write(1, 60)


def error_start(trial, line):
    trial.errors.expect("Traceback (most recent call last):",
                        f'  File "<bench>/ConnectedLight/Bench/experiment.py", line {line}, in <module>',
                        '    {"cut": cut, "hold": hold, "sign": sign, "sustain": sustain}[args.trial](listener, str(args.host))')
    trial.errors.numbers(r" +~+\^+")


def error_end(trial, details):
    trial.errors.expect('  File "<bench>/SocketClient/peer.py", line 18, in require',
                        '    raise ValueError(detail)', f"ValueError: {details}")


def early_sign(trial):
    """The Pi logged BUSY, then observed an already expired claim over HTTP."""
    sign_start(trial, 504)
    trial.status("ble", 1, 60)
    trial.command("1 3 30 BUSY")
    idle = trial.state("TAKEN", "idle", 0, expiries=2, age=503)
    trial.c6.expect("E (14978) transport_ws: Error read data(-1)")
    trial.end("read")
    errors = trial.errors
    error_start(trial, 308)
    errors.expect('  File "<bench>/ConnectedLight/Bench/experiment.py", line 161, in sign',
                  '    b = state(host, "TAKEN", "ble", 60)',
                  '  File "<bench>/ConnectedLight/Bench/experiment.py", line 24, in state',
                  '    require(s["owner"] == owner and s["current"] == int(value is not None)')
    errors.numbers(r" +~+\^+")
    errors.expect('            and s["percent"] == (value or 0), s)')
    errors.numbers(r" +\^+")
    error_end(trial, idle)


def sign(trial, ages):
    first, second, third = ages
    sign_start(trial, first)
    trial.state("TAKEN", "ble", 1, 60, expiries=1, age=first)
    trial.status("ble", 1, 60)
    trial.command("1 3 30 BUSY")
    trial.write(1, 60, 128)
    trial.command("1 3 30 APPLIED")
    trial.state("RECLAIMED", "web", 1, 30, expiries=2, age=second)
    trial.leave()
    trial.state("OTHER_LEFT", "web", 1, 30, expiries=2, age=second, drops=1)
    trial.delayed("1 4 80 540")
    trial.status("idle", 0)
    trial.command("1 4 50 APPLIED")
    trial.end()

    trial.connect()
    trial.session()
    trial.status("idle", 0)
    trial.command("1 5 100 STALE")
    trial.link()
    trial.write(1, 70)
    trial.command("2 1 60 BUSY")
    trial.leave()
    trial.state("HOLDER_LEFT", "idle", 0, expiries=3, age=third, drops=2, cuts=1)
    trial.command("2 1 60 APPLIED")
    trial.state("FINAL", "web", 2, 60, expiries=3, age=third, drops=2, cuts=1)
    trial.end()
    trial.state("CLOSED", "idle", 0, expiries=3, age=third, drops=2, cuts=1)


def late_drop(trial):
    """The 250 ms command expired before the Wi-Fi disconnect cutoff could win."""
    trial.connect()
    trial.status("web", 1)
    trial.state("START", "web", 1)
    trial.command("1 0 APPLIED")
    trial.timing("ZERO", tick=119683, expired_zero=1)
    trial.delayed("2 85 320")
    trial.command("2 85 APPLIED")
    trial.state("BEFORE_DROP", "web", 1, 85, expiries=1, age=254)
    trial.drop()
    trial.status("web", 2)
    trial.state("WIFI_BACK", "web", 2, expiries=2, age=254)
    trial.timing("AFTER_DROP", tick=119683, last=252098, longest=252098,
                 edges=2, expired_on=1, expired_zero=1)
    error_start(trial, 309)
    trial.errors.expect('  File "<bench>/ConnectedLight/Bench/experiment.py", line 93, in cut',
                        '    require(t["edges"] == 2 and t["web_cutoffs"] == 1 and not t["expired_on"], t)')
    trial.errors.numbers(r" +~+\^+")
    error_end(trial, trial.timers["AFTER_DROP"])
    trial.c6.expect("E (28779) transport_ws: Error read data(-1)")
    trial.end("read")
    trial.failed_connect(500, "delayed connect error: Connection reset by peer")


def cut(trial, ages):
    zero_age, active_age = ages
    trial.connect()
    trial.status("web", 1)
    trial.state("START", "web", 1)
    trial.command("1 0 APPLIED")
    # This maximum was already present before the first nonzero write.
    trial.timing("ZERO", tick=123316, expired_zero=1)
    trial.delayed("2 85 320")
    trial.command("2 85 APPLIED")
    trial.drop(-66)
    trial.status("web", 2)
    trial.state("WIFI_BACK", "web", 2, expiries=1, age=zero_age)
    trial.timing("AFTER_DROP", tick=123316, last=143553, longest=143553, edges=2,
                 expired_zero=1, cutoffs=1)

    trial.link("CUT")
    trial.write(1, 75, interactive=False)
    trial.s3.expect("CUT write_to_local_disconnect_us=89076")
    trial.s3.expect("END PASS")
    trial.c6.expect("LIGHT BLE left session=1")
    trial.state("CUT", "idle", 0, expiries=1, age=zero_age, drops=1, cuts=1)
    trial.command("1 70 STALE")
    trial.end()

    # Check the C6 host's own reset and sync, not just a central disappearance.
    trial.connect()
    trial.status("web", 3)
    trial.link()
    trial.status("ble", 2)
    trial.state("ATTACHED", "ble", 2, expiries=1, age=zero_age, drops=1, cuts=1)
    trial.write(77, 73)
    trial.pi.expect("USB S3 GONE")
    trial.c6.expect("TEST scheduling NimBLE host reset", "LIGHT BLE left session=2")
    trial.c6.expect("LIGHT BLE reset reason=12", "LIGHT BLE sync")
    trial.s3.expect("GONE reason=520")
    trial.s3.expect("END PASS")
    trial.state("RESET", "idle", 0, expiries=1, age=zero_age, drops=2, cuts=2)
    trial.command("1 70 STALE")
    trial.link()
    trial.status("ble", 3)
    trial.write(1, 50)
    trial.read(50, drops=2, cuts=2, expiries=1, age=zero_age)
    trial.leave()
    trial.state("RELINKED", "idle", 0, expiries=1, age=zero_age, drops=3, cuts=3)
    trial.end()

    trial.connect()
    trial.status("web", 4)
    trial.command("1 40 APPLIED")
    trial.state("RECOVERED", "web", 4, 40, expiries=1, age=zero_age, drops=3, cuts=3)
    trial.state("EXPIRED", "web", 4, expiries=2, age=active_age, drops=3, cuts=3)
    trial.timing("TIMING", tick=123316, last=248382, longest=248382, edges=10,
                 expired_on=1, expired_zero=1, cutoffs=1, writes=3)
    trial.end()


def hold(trial, polls, active):
    trial.connect()
    trial.status("web", 1)
    trial.state("START", "web", 1)
    trial.link("HOLD")
    trial.s3_hold()
    for _ in range(polls):
        trial.state("POLL", "web", 1)
    trial.state("POLL", "ble", 1, 60)
    trial.command("1 0 STALE")
    trial.drop(-65)
    trial.status("ble", 1, 60)
    for _ in range(active):
        trial.state("HOLD", "ble", 1, 60)
        trial.command("1 0 STALE")
    trial.c6.expect("LIGHT BLE left session=1")
    trial.state("HOLD", "idle", 0, drops=1)
    trial.pi.expect("USB S3 WAIT")
    trial.command("1 0 STALE")
    trial.end()

    trial.connect()
    trial.status("web", 3)
    trial.timing("TIMING", tick=119660, gap=210014, last=30088364, longest=30088364, edges=2, writes=301)
    trial.command("1 0 APPLIED")
    trial.end()


def renew(trial, elapsed):
    trial.connect()
    trial.session()
    trial.state("START", "idle", 0)
    for seq in range(1, 31):
        trial.command(f"1 {seq} 80 APPLIED")
    trial.pi.expect(f"RENEWAL_MS {elapsed}")


def interrupted(trial):
    renew(trial, 12370)
    trial.state("RENEWED", "web", 1, 80, expiries=6, age=503)
    trial.c6.expect("E (49128) transport_ws: Error read data(-1)")
    trial.end("read")
    error_start(trial, 309)
    trial.errors.expect('  File "<bench>/ConnectedLight/Bench/experiment.py", line 203, in sustain',
                        '    require(state(host, "RENEWED", "web", 80)["expiries"] == 0, "interrupted renewal")')
    trial.errors.numbers(r" +~+\^+")
    error_end(trial, "interrupted renewal")
    trial.failed_connect(500, "delayed connect error: Connection reset by peer")


def sustain(trial, ages, *, renewal, polls, busy, waiting, closing):
    first, second, third = ages
    renew(trial, renewal)
    trial.state("RENEWED", "web", 1, 80)
    trial.state("FREE", "idle", 0, expiries=1, age=first)

    trial.link("HOLD")
    trial.s3_hold(expiries=1, age=first)
    for _ in range(polls):
        trial.state("POLL", "idle", 0, expiries=1, age=first)
    trial.state("POLL", "ble", 1, 60, expiries=1, age=first)
    # Rejections must leave sequence 31 available on this very same session.
    for index in range(busy + waiting):
        # The last poll caught the explicit zero write just before the central left.
        value = 0 if index == busy + waiting - 1 else 60
        trial.state("HOLD", "ble", 1, value, expiries=1, age=first)
        if index < busy:
            trial.command("1 31 0 BUSY")
        else:
            trial.session()
    trial.c6.expect("LIGHT BLE left session=1")
    trial.state("HOLD", "idle", 0, expiries=1, age=first, drops=1)
    trial.pi.expect("USB S3 WAIT")
    trial.session()
    trial.command("1 31 0 APPLIED")
    trial.state("RECLAIMED", "web", 1, 0, expiries=1, age=first, drops=1)

    # A web disconnect cannot revoke another owner's active claim.
    trial.link()
    trial.write(1, 60)
    trial.state("BEFORE_CLOSE", "ble", 2, 60, expiries=2, age=second, drops=1)
    trial.end()
    trial.state("AFTER_CLOSE", "ble", 2, 60, expiries=2, age=second, drops=1)
    for _ in range(closing):
        trial.state("AWAIT_EXPIRY", "ble", 2, 60, expiries=2, age=second, drops=1)
    trial.state("AWAIT_EXPIRY", "idle", 0, expiries=3, age=third, drops=1)
    trial.read(0, expiries=3, age=third, drops=1)
    trial.leave()
    trial.connect()
    trial.session()
    trial.state("RELEASE", "idle", 0, expiries=3, age=third, drops=2)
    trial.command("2 1 50 APPLIED")
    trial.state("NEW", "web", 2, 50, expiries=3, age=third, drops=2)
    trial.end()


# Measured baselines for these captures, separate from the byte digests.
# Durations are from the reporting device, never subtraction of relay timestamps.
S3_ELF = "d027c2fedb1f9e9c59e08622828b4ad805c0f70b6b7ed62f4e43eba2b71d8b98"
SIGN_ELF = "1a231f3300fafb53d83084f38f0170e04f3129424a52f071308959a369f52684"


def offline(rows):
    """Check the stopped USB captures in acquisition order. No shared clock."""
    events = Events(rows)
    local = "LIGHT local peer=d7e212db"
    ready = f"WIFI READY target=esp32c6 app=connected_light elf={SIGN_ELF}"
    events.expect("# S3 HELLO",
                  f"BLE role=central id=sense sdk=v6.1.1 elf={S3_ELF} free=285952 min=285952 "
                  "largest=245760 app_stack_left=4512 host_stack_left=3344",
                  "# C6 before", *([local, ready] * 3), local,
                  "# S3 commands", "USB S3 LINK d7e212db", "CONNECTED scan_link_us=143674 discovery_us=119369",
                  "END PASS", "USB S3 WRITE 1 60 0", "WRITE seq=1 percent=60 bytes=5 att=0 roundtrip_us=24751",
                  "END PASS", "USB S3 READ 0", "READ percent=0 on=0 disconnects=0 cutoffs=0 expiries=1 last_age_ms=502",
                  "END PASS", "USB S3 LEAVE", "LEFT", "END PASS",
                  "# C6 after", SIGN_ELF[-38:], local, ready, "LIGHT BLE connected session=1",
                  *([local, ready] * 3), "LIGHT BLE left session=1", *([local, ready] * 3))
    require(not events, "extra pre-lease observations")


# Host receive times for the failed probes. They include transport and scheduling delays.
OBSERVATIONS = {
    "cut": {"PI COMMAND SET 2 85 APPLIED": 9264, "PI USB C6 DROP": 9265,
            "S3 WRITE seq=77 ": 18043, "C6 LIGHT BLE reset reason=12": 18140,
            "C6 LIGHT BLE sync": 18141, "S3 GONE reason=520": 20141},
    "sign1": {"S3 WRITE seq=1 percent=60 bytes=5 att=0 ": 4421, "PI WS STATUS ble ": 4590,
              "PI COMMAND SET 1 3 30 BUSY": 5014, "PI TAKEN ": 5104},
    "sign2": {"PI WS STATUS web ": 3613, "PI COMMAND SET 1 2 40 APPLIED": 4939,
              "PI USB S3 READ 40": 4939, "S3 READ percent=0 ": 5337},
    "cut1": {"PI COMMAND SET 2 85 APPLIED": 9526, "PI BEFORE_DROP ": 10991,
             "PI USB C6 DROP": 10992, "C6 WIFI disconnected ": 11177, "PI AFTER_DROP ": 17379},
}
FAILURES = {"sign1", "sign2", "cut1", "sustain4"}
TIMING_ELF = "cd6c547c92be267fe1ce9409776d7b9508f5f88fdd084ea68a082e4c314c7484"
RUNS = {
    "sustain": dict(c6_elf=SIGN_ELF, peer="a41d6f05", exercise=sustain,
                    observations=dict(ages=(502, 503, 501), renewal=3050, polls=4, busy=103, waiting=14, closing=4),
                    c6=(245292, 245744, 233972, 225280, 4424, 4752), sense=(285648, 285616, 245760, 4512, 3088),
                    links=((121249, 194411), (131807, 149397)), responses=(19114, 39144, 79133, 12431973),
                    hold=(39143.5, 79133, 12257643)),
    "sustain4": dict(c6_elf=SIGN_ELF, peer="401f1af6", exercise=interrupted, observations={},
                     c6=(249360, 249936, 240568, 229376, 4424, 4704), links=(), responses=(), hold=()),
    "sign": dict(c6_elf=SIGN_ELF, peer="8572bb62", exercise=sign, observations=dict(ages=(500, 502, 504)),
                 c6=(246500, 249372, 240232, 229376, 4416, 4736),
                 links=((124633, 179383), (119062, 179376)), responses=(18929, 27299, 59848, 133375), hold=()),
    "hold": dict(c6_elf=TIMING_ELF, peer="12183044", exercise=hold, observations=dict(polls=0, active=47),
                 c6=(246196, 248848, 236560, 229376, 4424, 4752), sense=(285648, 285632, 245760, 4512, 3088),
                 links=((229539, 179454),), responses=(19110, 39131, 89128, 12117091),
                 hold=(39131, 89128, 11987211)),
    "cut": dict(c6_elf=TIMING_ELF, peer="6f98d3da", exercise=cut, observations=dict(ages=(250, 250)),
                c6=(245264, 250624, 238096, 225280, 4340, 4784),
                links=((227832, 179353), (277790, 164378), (175764, 164383)),
                responses=(19614, 23409, 58621, 101644), hold=()),
    "cut1": dict(c6_elf=TIMING_ELF, peer="9cc87fb7", exercise=late_drop, observations={},
                 c6=(248732, 250616, 241176, 229376, 4340, 4704), links=(), responses=(), hold=()),
    "offline": dict(c6_elf=SIGN_ELF),
    "sign2": dict(c6_elf=SIGN_ELF, peer="1c904cc1", exercise=late_read, observations={},
                  c6=(None, None, 240756, None, 4424, None),
                  links=((218523, 179358),), responses=(26413, 26413, 26413, 26413), hold=()),
    "sign1": dict(c6_elf=SIGN_ELF, peer="7ff892fb", exercise=early_sign, observations={},
                  c6=(246264, 246264, 239864, 229376, 4424, 4704),
                  links=((405941, 179440),), responses=(22845, 43706, 64567, 87412), hold=()),
}
DIGESTS = {
    "sustain": "f05f7b6ca5a4657453bdfb08e18ef25e7c7fa9309e1a5ba5ed7fff73fa0c9ec9",
    "sustain4": "967d98d8eea55c2a86aa74544ae8e1ab134112651df61a2b720f08bbf4c3ef8a",
    "sign": "02c60ba1079f4bafdd95cbc55d67a16ee92b4195f828f14b20c6969d99c49ed3",
    "hold": "da053eda64ecac7ba36c3ec1d285dec6d82086f08fafb3514554fcd352ec6e5a",
    "cut": "0b3f79b8d4d25f7b1c4709af5aa21184e88060a2da40019ac3f89afd009ab8a0",
    "cut1": "c83086a17582f343ebe3bc480988bf3164c91bb8df18facc7224f9e257cdbcf2",
    "offline": "3ade4a7873c1544fcb81279acbd3e821b41f16c3a158df7e163d9cb71ead4b51",
    "sign2": "23645c21b822121cb3bc3397d25a037a7683461170f9f57d427e8299d3963efb",
    "sign1": "4af054ba51250af856dbdf5637c8f49c8f850ddd7ff67c5e7fab6296d0c311d9",
}


def measurements(trial):
    heap, low, block, stack = zip(*trial.ends) if trial.ends else ((), (), (), ())
    minimum, http = zip(*trial.http)
    return {
        "c6": (min(heap, default=None), max(heap, default=None), min(low + minimum),
               min(block, default=None), min(http), min(stack, default=None)),
        "links": tuple(trial.connections),
        "responses": (min(trial.times), median(trial.times), max(trial.times), sum(trial.times)) if trial.times else (),
        "hold": (median(trial.hold_us), max(trial.hold_us), sum(trial.hold_us)) if trial.hold_us else (),
    }


def check(name, text):
    capture = RUNS[name]
    lines = text.splitlines()
    require(lines[:2] == ["# C6 FLASH verified elf=" + capture["c6_elf"],
                          "# S3 FLASH verified elf=" + S3_ELF], "unexpected firmware")
    if name == "offline":
        offline(lines[2:])
        return {}
    data = Trial("\n".join(lines[2:]), capture["peer"], name)
    for label, expected in OBSERVATIONS.get(name, {}).items():
        times = [int(row.split()[0]) for row in lines[2:] if row.split(" ", 1)[1].startswith(label)]
        require(times == [expected], f"relay time changed for {label}")
    capture["exercise"](data, **capture["observations"])
    data.finish(name)
    if name == "sustain4":
        times = [int(row.split()[0]) for row in lines if " PI COMMAND SET " in row]
        long = [(i, b - a) for i, (a, b) in enumerate(zip(times, times[1:]), 2) if b - a > 500]
        require(long == [(8, 1279), (10, 1431), (12, 2798), (13, 1498), (20, 1314), (25, 1342)],
                "changed intervals between relayed replies")
    require(data.sense == capture.get("sense", ()), "changed Sense margins")
    summary = measurements(data)
    for field, observed in summary.items():
        require(observed == capture[field], f"{name} changed {field} measurements: {observed}")
    summary["timers"] = data.timers
    return summary


def archived(name):
    return (RESULTS / (name + ".txt")).read_bytes().decode()


if __name__ == "__main__":
    for name in RUNS:
        text = archived(name)
        summary = check(name, text)
        require(sha256(text.encode()).hexdigest() == DIGESTS[name], f"changed {name} archive")
        if name == "offline":
            print("offline verified. S3 reported one expiry at age 502 ms before the C6 joined Wi-Fi.")
            continue
        heap, top, minimum, block, http, socket = summary["c6"]
        outcome = "recorded observation failure confirmed" if name in FAILURES else "passed"
        details = f"C6 minimum={minimum} http_stack={http}"
        if block is not None:
            details += f" largest_low={block} ws_stack={socket}"
        print(f"{name} {outcome}. {details}")
        for label, fields in summary["timers"].items():
            print(f"  {label}", *(f"{k}={v}" for k, v in fields.items()))
        if summary["hold"]:
            mid, peak, total = summary["hold"]
            print(f"  300 nonzero ATT writes median_us={mid} max_us={peak} total_us={total}")
