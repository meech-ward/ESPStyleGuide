"""Compile in an activated ESP-IDF shell. No ports, credentials or devices."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Examples/Bench"))
sys.path.insert(0, str(ROOT / "tools"))
import bench
import sdk


def verify(app, board, directory):
    # Use the same preflight as the physical bench without invoking any USB operations.
    sdk.check_flags(directory)
    manifest, files = bench.image(directory, board)
    chip, capacity = bench.PROFILES[board]
    print(f"PASS {app} {board} {chip} {capacity} app={len(files['0x10000'])} bytes "
          f"elf={manifest['elf']}", flush=True)


def main():
    for chip in ("esp32c6", "esp32s3"):
        sdk.environment(chip)
    with TemporaryDirectory(prefix="xiao-") as scratch:
        project = Path(scratch).resolve() / "my-xiao"
        subprocess.run([sys.executable, "-B", "Scripts/check-starter.py", "--copy-to", project],
                       cwd=ROOT, check=True)
        for board in ("c6", "sense", "plus"):
            subprocess.run(["./build.sh", board], cwd=project, check=True)
            verify("USB", board, project / ".build" / board)

    ble = ROOT / "Examples/Control/Ble"
    # Keep the firmware build in the same layout as the documented BLE exercise.
    for board, role, directory in (("c6", "esp32c6", "esp32c6"), ("sense", "sense", "esp32s3-sense")):
        subprocess.run(["./build.sh", role], cwd=ble, check=True)
        verify("BLE", board, ble / ".build" / directory)


if __name__ == "__main__":
    main()
