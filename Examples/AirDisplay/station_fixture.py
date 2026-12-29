"""Serve 72 display polls on port 8110, or --live N fixed-value polls. Stop after 120 s."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
import signal
from time import monotonic_ns


class Station:
    def __init__(self, live=False):
        self.live = live
        self.count = self.seq = self.sampled_ms = 0
        self.boot = "0123456789abcdef"
        self.values = "ppm=812 temp_mc=21700 rh_milli=45800"

    def reply(self, now_ms):
        self.count += 1
        n = self.count
        # The fault windows count polls. Only the five-second conversion
        # clock advances sample IDs, even if the client misses several polls.
        if not self.live and 49 <= n <= 52:
            self.seq = 0
            return 200, "EMPTY error=0", "state=WAITING seq=0 age_ms=0 boot=-"

        if not self.live and n == 53:
            self.boot = "feedfacecafebeef"
            self.values = "ppm=963 temp_mc=23400 rh_milli=52100"

        if n == 1 or (not self.live and n in (37, 53)):
            # First good conversion at startup or on resuming after the outage.
            self.sampled_ms = now_ms
            self.seq += 1
        elif self.live or n <= 15 or n >= 37:
            elapsed = (now_ms - self.sampled_ms) // 5000
            self.seq += elapsed
            self.sampled_ms += elapsed * 5000

        age = now_ms - self.sampled_ms
        retained = f"seq={self.seq} age_ms={age} boot={self.boot}"
        if not self.live and 33 <= n <= 36:
            return 503, "Offline", f"state=OFFLINE {retained}"

        error = 263 if not self.live and 16 <= n <= 20 else 0
        # Polls 21–32 clear the error without completing another conversion.
        # The display includes HTTP round-trip time, so it can go stale first.
        state = "SENSOR" if error else "STALE" if age >= 12000 else "LIVE"
        body = (f"SAMPLE boot={self.boot} seq={self.seq} {self.values} "
                f"age_ms={age} error={error}")
        return 200, body, f"state={state} {retained}"


class Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/latest":
            self.send_error(404)
            return
        station = self.server.station
        status, text, expected = station.reply(monotonic_ns() // 1_000_000)
        data = text.encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        print(f"STATION request={station.count} status={status} {expected}", flush=True)


class Server(HTTPServer):
    def handle_error(self, request, client_address):
        # Abort a partial exchange instead of silently advancing the scenario.
        raise SystemExit("Incomplete station exchange") from None


def expired(*_):
    raise SystemExit("Station timed out after 120 seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bind", type=IPv4Address)
    parser.add_argument("--live", type=int, metavar="N", help="only live readings for 1–90 polls")
    args = parser.parse_args()
    if args.bind.is_unspecified or (args.live is not None and not 1 <= args.live <= 90):
        parser.error("Choose one local IPv4 address and 1–90 live polls")
    target = args.live or 72
    signal.signal(signal.SIGALRM, expired)
    signal.alarm(120)
    with Server((str(args.bind), 8110), Handler) as server:
        server.station = Station(live=args.live is not None)
        print(f"STATION ready port=8110 polls={target}", flush=True)
        while server.station.count < target:
            server.handle_request()
