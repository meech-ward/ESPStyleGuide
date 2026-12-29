"""Pair each recorded C6 request or refusal with the Pi's independent evidence."""
from hashlib import sha256
from pathlib import Path
import re

RESULTS = Path(__file__).resolve().parent / "results"
IMAGES = {
    "first": "61f546db64f6b635db40322a86e05600535b057648219f15dadcb44223c68099",
    "verified": "3ef1a3082677247c39dff917cd6c1e1db8bab0ad6e20a7ecd52709a20dbe2e5e",
    "shared": "50a04e39fd33e370d8c3f32304edb808e8ba06079fb1609a59c33b1feace42f0",
}
# Radio diagnostic, header timeout and certificate warning times
# on the device clock, in milliseconds. One recording did not contain a radio diagnostic.
EVENTS = {
    "first": (None, 27658, (28968,) * 4),
    "verified": (11038, 19638, (20938,) * 4),
    "shared": (7058, 12238, (13558, 13568, 13568, 13568)),
}
# Elapsed microseconds, minimum internal heap and task stack margin in bytes.
# Keep these observations separate from the outcome required by the scenario.
OBSERVED = {
    "first": [(544435, 278744, 8968), (490888, 278744, 8968), (492932, 278724, 8928),
              (3449215, 278708, 8848), (488736, 278552, 8848), (495133, 278552, 8848),
              (81890, 278552, 8848)],
    "verified": [(1868188, 278756, 8896), (2552036, 278756, 8816), (494756, 278756, 8816),
                 (3446186, 278744, 8816), (484101, 278556, 8816), (487280, 278556, 8816),
                 (82698, 278336, 8816), (487473, 278336, 8816)],
    "shared": [(513301, 278780, 8848), (486262, 278780, 8848),
               (495186, 278576, 8848), (3446971, 278576, 8768),
               (498756, 278576, 8768), (491683, 278576, 8768),
               (90673, 278352, 8768), (495113, 278352, 8768)],
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pair(name, board_text, peer_text):
    board = iter(board_text.splitlines())
    peer = iter(peer_text.splitlines())
    verified = name != "first"
    radio, timeout_ms, failure_times = EVENTS[name]

    def expect(lines, wanted):
        actual = next(lines, None)
        require(actual == wanted, f"expected {wanted}, got {actual}")

    expect(board, "FLASH verified elf=" + IMAGES[name])
    expect(board, "# USB clock")
    if not verified:
        expect(board, "TIME invalid")  # Framing newline in the original console.
    expect(board, "TIME OK")
    expect(board, "# USB join")
    expect(board, "WIFI ip=<IPv4>")
    expect(board, "# USB source")
    expect(board, "WIFI source=ok")
    if radio is not None:
        expect(board, f"W ({radio}) wifi:<ba-add>idx:0, ifx:0, tid:0, TAHI:<radio>, TALO:<radio>, "
                      "(ssn:1, win:64, cur_ssn:1), CONF:0xc0000005")
    expect(peer, "READY port=8443")

    stored = set()
    attempts = {}
    observations = []
    order = [1, 2, 2, 3, 3, 4, 6]
    if verified:
        order.append(5)
    for seq in order:
        attempt = attempts[seq] = attempts.get(seq, 0) + 1
        status, length, header_error, tls = 200, 6, 0, 0
        result = "ack"
        if seq == 6:
            expect(peer, "TLS wrong_name=refused")
            diagnostics = (
                "esp-tls-mbedtls: mbedtls_ssl_handshake returned -0x2700",
                "esp-tls: Failed to open new connection",
                "transport_base: Failed to open a new connection",
                "HTTP_CLIENT: Connection failed, sock < 0",
            )
            for at, line in zip(failure_times, diagnostics):
                expect(board, f"E ({at}) {line}")
            status, length, tls = 0, 0, 0x2700
            result = "certificate" if verified else "open"
        else:
            effect = "repeat" if seq in stored else "new"
            delay = 6 if seq == 3 and attempt == 1 else 0
            if seq == 2 and attempt == 1:
                effect, status, length, result = "busy", 503, 5, "busy"
            else:
                stored.add(seq)
            if seq == 4:
                length, result = 128, "size"
            expect(peer, f"PUT seq={seq} effect={effect} status={status} bytes={length} delay_s={delay}")
            if delay:
                expect(board, f"W ({timeout_ms}) HTTP_CLIENT: Connection timed out before data was ready!")
                status, length, header_error, result = 0, 0, -28679, "timeout"

        size = f"length={length} header_error={header_error}" if verified else f"length={header_error or length}"
        retry = int(result in ("timeout", "busy"))
        prefix = (f"HTTPS seq={seq} attempt={attempt} result={result} status={status} {size} "
                  f"tls={tls} flags=0 retry={retry} ")
        match = re.fullmatch(prefix + r"us=([1-9]\d*) minimum=([1-9]\d*) stack=([1-9]\d*)", next(board, ""))
        require(match, prefix)
        us, minimum, stack = map(int, match.groups())
        if observations:
            require(minimum <= observations[-1][1] and stack <= observations[-1][2], "low water increased")
        if result == "timeout":
            require(3_000_000 <= us < 6_000_000, "expected timeout during peer delay")
        observations.append((us, minimum, stack))

    require(observations == OBSERVED[name], "measurements changed")
    if verified:
        requests = sum(attempts.values()) - attempts[6]
        expect(peer, f"PASS requests={requests} stored={len(stored)} duplicate=1 refused=1")
    expect(board, "HTTPS PASS" if verified else "HTTPS FAIL")
    expect(board, None)
    expect(peer, None)
    return f"{name} attempts={len(order)} stored={len(stored)} minimum={minimum} stack={stack}"


def transcripts(name):
    return tuple((RESULTS / f"{name}-{role}.txt").read_text() for role in ("board", "peer"))


def replay():
    pending = {f"results/{name}-{role}.txt" for name in IMAGES for role in ("board", "peer")}
    for line in (RESULTS / "SHA256SUMS").read_text().splitlines():
        digest, path = line.split("  ")
        require(path in pending, "unexpected transcript")
        pending.remove(path)
        require(sha256((RESULTS.parent / path).read_bytes()).hexdigest() == digest, path)
    require(not pending, "missing transcript")
    for name in IMAGES:
        print("HTTPS replay", pair(name, *transcripts(name)))


if __name__ == "__main__":
    replay()
