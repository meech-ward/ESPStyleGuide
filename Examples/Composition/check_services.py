"""Try two BLE services in one translation unit with each AirBle build's compiler."""
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

EXAMPLES = Path(__file__).resolve().parents[1]
DIAL = "Control/Ble/main/bench.hpp"
AIR = "AirBle/main/bench.hpp"
FILES = (DIAL, AIR, "Control/control.hpp", "Control/Ble/main/role.hpp", "Control/Ble/main/wire.hpp",
         "AirBle/main/wire.hpp", "AirStation/snapshot.hpp")


def compiler(target, role):
    build = EXAMPLES / "AirBle" / ".build" / target
    database = build / "compile_commands.json"
    if not database.is_file():
        sys.exit("Build both profiles first with ./check.sh air-ble from the workspace root.")
    source = EXAMPLES / "AirBle" / "main" / role
    record = next(entry for entry in json.loads(database.read_text()) if Path(entry["file"]) == source)
    args = shlex.split(record["command"])
    # Drop the original input and output. Retain the SDK headers and generated sdkconfig.
    if args[-4] != "-o" or args[-2:] != ["-c", str(source)]:
        sys.exit("Compile command layout changed. Check the input and output arguments.")
    return args[:-4] + ["-fdiagnostics-color=never", "-fsyntax-only"], record["directory"]


def check(target, role):
    command, cwd = compiler(target, role)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for name in FILES:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(EXAMPLES / name, root / name)

        source = root / "client.cpp"
        for headers in ((AIR,), (DIAL,), (DIAL, AIR), (AIR, DIAL)):
            code = "".join(f'#include "{header}"\n' for header in headers)
            if len(headers) == 2:
                code += """#include <algorithm>
static_assert(!std::ranges::equal(bench::dial_service.value, bench::service.value));
static_assert(!std::ranges::equal(bench::dial.value, bench::reading.value));
"""
            source.write_text(code)
            trial = subprocess.run([*command, str(source)], cwd=cwd)
            if trial.returncode:
                sys.exit(f"{target} failed on {headers}")
        print(f"{target} service headers passed separately and together in both include orders")


if __name__ == "__main__":
    check("esp32c6", "peripheral.cpp")
    check("esp32s3", "central.cpp")
