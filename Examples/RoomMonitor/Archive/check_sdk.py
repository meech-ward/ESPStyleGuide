"""Run the firmware worker and IDF TLS stack against the real receiver on loopback."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

import identity
import serve

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[1]
ROOT = EXAMPLES.parent
OUT = ROOT / "work/room-build/https-next"
DURABLE = HERE / ".build/sdk-durable"


def stage(out, port, ca, durable):
    main = out / "main"
    (main / "lwip").mkdir(parents=True, exist_ok=True)
    (out / "CMakeLists.txt").write_text("""cmake_minimum_required(VERSION 3.22)
set(COMPONENTS main)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(room_tls)
""")
    (out / "sdkconfig.defaults").write_text("""CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS=y
CONFIG_MBEDTLS_HAVE_TIME=y
CONFIG_MBEDTLS_HAVE_TIME_DATE=y
CONFIG_MBEDTLS_CERTIFICATE_BUNDLE=n
""")
    sources = [HERE / "loopback.cpp", HERE.parent / "main/archive.hpp",
               HERE.parent / "main/outbox_status.hpp", HERE.parent / "main/model.hpp",
               EXAMPLES / "components/bench_wifi/include/bench_wifi.h",
               EXAMPLES / "HttpsSample/main/transfer.hpp", EXAMPLES / "HttpsSample/main/protocol.hpp"]
    defines = ""
    if durable:
        storage = EXAMPLES / "OfflineStorage"
        shutil.copyfile(storage / "Comparison/partitions.csv", out / "partitions.csv")
        with (out / "sdkconfig.defaults").open("a") as settings:
            settings.write('CONFIG_PARTITION_TABLE_CUSTOM=y\nCONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions.csv"\n')
        sources += [HERE / "durable_probe.cpp", HERE.parent / "main/durable.cpp",
                    storage / "Common/storage.hpp", storage / "FlashRing/flash_ring.cpp",
                    storage / "FlashRing/flash_ring.hpp"]
        digest = sha256(ca.encode()).hexdigest()
        destination = sha256(f"telemetry.test/{digest}".encode()).hexdigest()[:16]
        defines = f'target_compile_definitions(${{COMPONENT_LIB}} PRIVATE ROOM_DESTINATION=0x{destination}ULL)\n'
    else:
        sources += [HERE / "probe.cpp", HERE.parent / "main/archive.cpp"]
    names = " ".join(source.name for source in sources if source.suffix == ".cpp")
    deps = "esp_http_client esp_timer mbedtls" + (" esp_partition" if durable else "")
    (main / "CMakeLists.txt").write_text(
        f'idf_component_register(SRCS {names} ca.cpp PRIV_INCLUDE_DIRS "." PRIV_REQUIRES {deps})\n' + defines)
    (main / "lwip/inet.h").write_text("#include <arpa/inet.h>\n")
    (main / "lwip/sockets.h").write_text("#include <sys/socket.h>\n")
    (main / "ca.cpp").write_text(
        'extern "C" const char test_ca[] asm("_binary_test_ca_start") = R"(' + ca + ')";\n')
    for source in sources:
        shutil.copyfile(source, main / source.name)
    # Bind first. Never send a request to an unrelated listener at the default port.
    source = (HERE.parent / "main/request.hpp").read_text()
    if source.count("config.port = 8443;") != 1:
        raise SystemExit("Check the worker's configured endpoint")
    (main / "request.hpp").write_text(source.replace("config.port = 8443;", f"config.port = {port};"))


def build(port, ca, *, durable=False):
    out = DURABLE if durable else OUT
    folder = out / "build"
    os.environ.update(IDF_TARGET="linux", IDF_COMPONENT_MANAGER="0",
                      CMAKE_BUILD_PARALLEL_LEVEL="2", IDF_PY_BUILD_JOBS="2")
    subprocess.run([sys.executable, "-B", "tools/sdk.py", "linux", folder], cwd=ROOT, check=True)
    stage(out, port, ca, durable)
    subprocess.run(["idf.py", "--preview", "-B", folder, f"-DSDKCONFIG={folder}/sdkconfig",
                    "reconfigure"], cwd=out, check=True)
    subprocess.run(["cmake", "--build", folder, "--parallel", "2"], cwd=out, check=True)
    return folder


def exercise(server, database, mode, expected, stats, rows):
    names = []
    server.context.set_servername_callback(lambda sock, name, context: names.append(name))
    worker = Thread(target=server.serve_forever, args=(0.05,))
    worker.start()
    try:
        env = os.environ.copy()
        env.pop("ROOM_SERIES", None)
        if mode == "recovery":
            env["ROOM_SERIES"] = "1"
        if mode == "busy":
            database.execute("BEGIN IMMEDIATE")
        completed = subprocess.run([OUT / "build/room_tls.elf"], cwd=OUT, env=env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    finally:
        database.rollback()
        server.shutdown()
        worker.join()
    log = completed.stdout
    actual = re.findall(r"^ARCHIVE seq=\d+ result=(\w+) ", log, re.MULTILINE)
    sent, failed, retries = stats
    summary = f"RESULT sent={sent} dropped=0 failed={failed} retries={retries}"
    stored = database.execute("SELECT boot,sequence,time_ms,ppm,temp_mc,rh_milli "
                              "FROM readings ORDER BY rowid").fetchall()
    if (completed.returncode or actual != expected or summary not in log.splitlines()
            or names != ["telemetry.test"] * (sent + failed + retries) or stored != rows
            or "Failed to post http_client event" in log):
        raise SystemExit(f"{mode} failed, names={names}, rows={stored}\n{log}")
    print(f"{mode} {summary} connections={len(names)} rows={len(stored)}", flush=True)


def run(directory, *, durable=False):
    good, other, db = directory / "good", directory / "other", directory / "test.db"
    identity.make(good)
    if durable:
        from durable_sdk import check
        with serve.Server(("127.0.0.1", 0), good, db, refuse_first=True) as server:
            folder = build(server.server_port, (good / "ca.pem").read_text(), durable=True)
            check(server, directory, folder)
        return
    identity.make(other)
    with serve.Server(("127.0.0.1", 0), other, db, lose_first_ack=True) as server:
        build(server.server_port, (good / "ca.pem").read_text())
        with closing(sqlite3.connect(db)) as conn:
            exercise(server, conn, "other_ca", ["certificate"], (0, 1, 0), [])
            server.context.load_cert_chain(good / "server.pem", good / "server.key")
            exercise(server, conn, "busy", ["busy"], (0, 1, 1), [])
            boot = "fedcba9876543210"
            exercise(server, conn, "recovery", ["ack", "ack", "refused", "ack"], (3, 1, 1), [
                (boot, 1, 5000, 850, -1234, 65000),
                (boot, 4294967295, 2**63 - 1, 65535, 130000, 100000),
            ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--durable", action="store_true", help="test the persistent queue and real one-minute retry")
    args = parser.parse_args()
    out = DURABLE if args.durable else OUT
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out) as temp:
        run(Path(temp), durable=args.durable)
