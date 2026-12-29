"""Pi-only HTTPS fixture for five synthetic samples. Use an isolated network."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic, sleep

EXPECTED = "telemetry.test"
OTHER = "different.test"
DELAY = 6


def identities(ca):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with TemporaryDirectory() as scratch:
        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=scratch, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE)

        base = ["req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-noenc", "-sha256"]
        openssl(*base, "-x509", "-days", "2", "-subj", "/CN=Temporary telemetry CA",
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-keyout", "ca.key", "-out", "ca.pem")
        openssl(*base, "-subj", "/CN=" + EXPECTED, "-keyout", "server.key", "-out", "request")
        root = Path(scratch)
        (root / "extensions").write_text("basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
            f"subjectAltName=DNS:{EXPECTED}\n")
        openssl("x509", "-req", "-in", "request", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-sha256", "-extfile", "extensions", "-out", "server.pem")
        openssl("verify", "-CAfile", "ca.pem", "-verify_hostname", EXPECTED, "server.pem")
        context.load_cert_chain(root / "server.pem", root / "server.key")
        with ca.open("xb") as public:
            public.write((root / "ca.pem").read_bytes())
    # The SSL context retains the leaf key. No private files outlive setup.
    return context


class Samples:
    expected = (1, 2, 2, 3, 3, 4, 5)
    busy_at = 2
    delay_at = 3
    oversized_at = 4

    def __init__(self):
        self.values = {}
        self.order = []
        self.duplicates = 0

    def complete(self):
        return tuple(self.order) == self.expected and set(self.values) == set(self.expected)

    def fields(self, seq, payload):
        if seq not in range(1, 6) or payload != f"{seq} {400 + seq}\n".encode():
            raise ValueError("bad synthetic sample")
        return f"seq={seq}"

    def put(self, seq, payload):
        fields = self.fields(seq, payload)
        self.order.append(seq)
        if seq == self.busy_at and self.order.count(seq) == 1:
            return fields, "busy", 503, b"BUSY\n", 0
        if seq in self.values:
            if self.values[seq] != payload:
                raise ValueError("sequence reused for a different value")
            self.duplicates += 1
            action = "repeat"
        else:
            self.values[seq] = payload
            action = "new"
        reply = b"x" * 128 if seq == self.oversized_at else f"ACK {seq}\n".encode()
        delay = DELAY if seq == self.delay_at and action == "new" else 0
        return fields, action, 200, reply, delay


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Exclude network identifiers from the transcript.

    def do_PUT(self):
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if not 1 <= size <= 16 or self.headers.get("Transfer-Encoding"):
                raise ValueError("invalid length")
            seq = int(self.path.removeprefix("/samples/"))
            if self.path != f"/samples/{seq}":
                raise ValueError("invalid path")
            payload = self.rfile.read(size)
            with self.server.lock:
                fields, effect, status, reply, delay = self.server.samples.put(seq, payload)
                print(f"PUT {fields} effect={effect} status={status} bytes={len(reply)} delay_s={delay}",
                      flush=True)
        except ValueError:
            with self.server.lock:
                self.server.failures += 1
                print("HTTP invalid_request", flush=True)
            self.send_error(400)
            return
        if delay:
            sleep(delay)  # The effect is already visible to a second handler.
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(reply)))
            self.send_header("Content-Type", "text/plain")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(reply)
        except OSError:
            if not delay and seq != self.server.samples.oversized_at:
                raise
        if seq == self.server.samples.expected[-1]:
            self.server.done.set()


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, host, context, samples):
        self.lock = Lock()
        self.done = Event()
        self.samples = samples
        self.refusals = 0
        self.failures = 0
        self.context = context
        context.sni_callback = self.observe
        super().__init__((host, 8443), Handler)
        self.timeout = .25

    def observe(self, sock, name, context):
        self.sni = name  # Record only. Present the same certificate either way.

    def get_request(self):
        raw, endpoint = super().get_request()
        raw.settimeout(8)
        self.sni = None
        try:
            client = self.context.wrap_socket(raw, server_side=True)
        except OSError:
            raw.close()
            if self.sni == OTHER:
                self.refusals += 1
                print("TLS wrong_name=refused", flush=True)
            else:
                self.failures += 1
                print("TLS unexpected_failure", flush=True)
            raise
        if self.sni != EXPECTED:
            self.failures += 1
            client.close()
            raise OSError("unexpected handshake success")
        return client, endpoint

    def handle_error(self, request, client_address):
        self.failures += 1
        print("HTTP unexpected_failure", flush=True)


def main(samples, *, refused, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--ca-out", type=Path, required=True)
    args = parser.parse_args()
    if args.bind.is_unspecified or args.bind.is_multicast or int(args.bind) == 0xffffffff:
        parser.error("bind to the individual IPv4 address of the bench interface")
    with Server(str(args.bind), identities(args.ca_out), samples) as server:
        print("READY port=8443", flush=True)
        end = monotonic() + 1800
        while not server.done.is_set() and monotonic() < end:
            server.handle_request()
    if server.failures or server.refusals != refused or not server.done.is_set() or not samples.complete():
        raise SystemExit("FAIL unexpected session history")
    print(f"PASS requests={len(samples.order)} stored={len(samples.values)} "
          f"duplicate={samples.duplicates} refused={server.refusals}", flush=True)


if __name__ == "__main__":
    main(Samples(), refused=1, description=__doc__)
