"""A short, repeatable /latest fixture on one explicit local IPv4 address."""
import argparse
from http.server import HTTPServer, BaseHTTPRequestHandler
from ipaddress import IPv4Address
import time


def reading(seq, age, ppm=612, error=0, boot="0123456789abcdef"):
    return (f"SAMPLE boot={boot} seq={seq} ppm={ppm} temp_mc=21700 "
            f"rh_milli=45800 age_ms={age} error={error}")


steps = [
    ("empty", 200, "EMPTY error=0"),
    ("new", 200, reading(1, 100)),
    ("old", 200, reading(1, 13_000)),
    ("still-old", 200, reading(1, 100)),
    ("malformed", 200, "SAMPLE broken"),
    ("conflict", 200, reading(1, 0, ppm=999)),
    ("unavailable", 503, "Offline"),
    ("sensor-error", 200, "EMPTY error=263"),
    ("recovered", 200, reading(2, 90, ppm=770)),
    # A failed batch retains its ID, value and fault while the next batch starts.
    ("sample-error", 200, reading(2, 2_090, ppm=770, error=263)),
    ("retry-same-reading", 200, reading(2, 3_090, ppm=770, error=263)),
    ("truncated", 200, reading(3, 0, ppm=999)),
    ("after-truncation", 200, reading(3, 80, ppm=781)),
    ("oversized", 200, "x" * 240),
    ("after-oversize", 200, reading(4, 80, ppm=792)),
    ("new-boot", 200, reading(1, 80, ppm=812, boot="feedfacecafebeef")),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/latest":
            self.send_error(404)
            return
        index = self.server.count
        name, status, raw = steps[index % len(steps)]
        payload = raw.encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        # A valid-looking payload whose declared body is incomplete must
        # never advance the display's sequence number.
        length = len(payload) + (12 if name == "truncated" else 0)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        self.wfile.write(payload)
        self.server.count += 1
        print(f"FIXTURE request={self.server.count} state={name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bind", type=IPv4Address)
    parser.add_argument("--cycles", type=int, default=1)
    args = parser.parse_args()
    if args.bind.is_unspecified or not 1 <= args.cycles <= 20:
        parser.error("Choose a specific local address and 1–20 cycles")
    target = args.cycles * len(steps)
    with HTTPServer((str(args.bind), 8110), Handler) as server:
        server.timeout = 1
        server.count = 0
        expires = time.monotonic() + 60 + target * 2
        print("FIXTURE ready port=8110", flush=True)
        while server.count < target and time.monotonic() < expires:
            server.handle_request()
        if server.count != target:
            raise SystemExit("Incomplete fixture sequence")
