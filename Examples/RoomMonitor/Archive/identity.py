"""Create a fresh TLS identity for one isolated room monitor bench."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def make(directory):
    openssl = os.environ.get("OPENSSL") or shutil.which("openssl")
    if not openssl:
        raise SystemExit("Install OpenSSL 3 and set OPENSSL to its executable")
    if not subprocess.check_output([openssl, "version"]).startswith(b"OpenSSL 3"):
        brew = Path("/opt/homebrew/opt/openssl@3/bin/openssl")
        if "OPENSSL" in os.environ or not brew.is_file():
            raise SystemExit("Set OPENSSL to an OpenSSL 3 executable")
        openssl = brew

    def run(*args):
        subprocess.run([openssl, *args], cwd=directory, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    # Don't replace keys previously used for another device or database.
    directory.mkdir(mode=0o700)
    base = ["req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-noenc", "-sha256"]
    with TemporaryDirectory(dir=directory) as tmp:
        scratch = Path(tmp).resolve()
        ca = scratch / "ca.key"
        csr = scratch / "request"
        extensions = scratch / "extensions"
        run(*base, "-x509", "-days", "31", "-subj", "/CN=Room bench CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout", ca, "-out", "ca.pem")
        run(*base, "-subj", "/CN=telemetry.test", "-keyout", "server.key", "-out", csr)
        extensions.write_text("basicConstraints=critical,CA:FALSE\n"
                              "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
                              "subjectAltName=DNS:telemetry.test\n")
        run("x509", "-req", "-in", csr, "-CA", "ca.pem", "-CAkey", ca,
            "-CAserial", scratch / "ca.srl", "-CAcreateserial", "-days", "30",
            "-sha256", "-extfile", extensions, "-out", "server.pem")
        run("verify", "-CAfile", "ca.pem", "-verify_hostname", "telemetry.test", "server.pem")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory on the receiver")
    args = parser.parse_args()
    make(args.directory)
    print("Use only ca.pem for the monitor build. Keep server.key on the receiver.")
