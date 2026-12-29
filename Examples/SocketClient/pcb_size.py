"""Measure sizeof(struct tcp_pcb) with the isolated C6 build's lwIP flags."""
import json
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory


def measure():
    build = Path(__file__).resolve().parent / ".build/esp32c6"
    commands = json.loads((build / "compile_commands.json").read_text())
    row = next(cmd for cmd in commands if cmd["file"].endswith("/lwip/src/core/tcp.c"))
    args = shlex.split(row["command"])
    flags = args[:args.index("-o")]
    compiler = Path(flags[0])
    nm = compiler.with_name(compiler.name.removesuffix("gcc") + "nm")
    with TemporaryDirectory() as tmp:
        output = Path(tmp) / "probe.o"
        subprocess.run([*flags, "-o", output, "-c", "-x", "c", "-"], check=True,
                       cwd=row["directory"], text=True,
                       input='#include "lwip/tcp.h"\nchar probe[sizeof(struct tcp_pcb)];\n')
        symbols = subprocess.check_output([nm, "-S", output], text=True)
        _, size, _, _ = next(line.split() for line in symbols.splitlines() if line.endswith(" B probe"))
        print(f"C6 sizeof(struct tcp_pcb) = {int(size, 16)} bytes, before allocator overhead")
    for key in ("MAX_ACTIVE_TCP", "TCP_MSL"):
        config = re.search(rf"^CONFIG_LWIP_{key}=\d+$", (build / "sdkconfig").read_text(), re.M)
        print(config[0])


if __name__ == "__main__":
    measure()
