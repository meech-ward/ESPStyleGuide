"""Delay one part of an HTTP reply at a time on the isolated panel test port."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
from time import monotonic, sleep

from fixture import reading

# Delays before headers, before the first body bytes, before the last bytes.
# Each delayed operation gets a distinct next reading on the same board boot.
delays = [(0, 0, 0), (1700, 0, 0), (0, 0, 0), (0, 0, 1700), (0, 0, 0),
          (750, 750, 750), (0, 0, 0)]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/latest":
            self.send_error(404)
            return
        n = self.server.count
        head, first, tail = delays[n % len(delays)]
        self.server.count += 1
        began = monotonic()
        payload = reading(n+1, 0, ppm=610+n).encode("ascii")
        result = "sent"
        try:
            sleep(head / 1000)
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            sleep(first / 1000)
            self.wfile.write(payload[:16])
            sleep(tail / 1000)
            self.wfile.write(payload[16:])
        except (BrokenPipeError, ConnectionResetError):
            result = "closed"
        print(f"DELAY seq={n+1} header={head} body={first} tail={tail} "
              f"elapsed_ms={round((monotonic()-began)*1000)} local={result}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bind", type=IPv4Address)
    args = parser.parse_args()
    if args.bind.is_unspecified:
        parser.error("Choose one bench IPv4 address")
    with HTTPServer((str(args.bind), 8110), Handler) as server:
        server.timeout = 1
        server.count = 0
        until = monotonic() + 100
        print("DELAY ready", flush=True)
        while server.count < 2 * len(delays) and monotonic() < until:
            server.handle_request()
        if server.count != 2 * len(delays):
            raise SystemExit("Incomplete trial")
