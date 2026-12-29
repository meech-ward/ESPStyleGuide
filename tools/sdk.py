"""Check the selected ESP-IDF before a build and its effective flags afterwards."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from urllib.request import urlopen

STABLE = (6, 1, 1)  # CI reference and offline floor. See CONTRIBUTING.md before upgrading.
REFERENCE = "v" + ".".join(map(str, STABLE))
# Executable prefix and package name in the active SDK's tools.json.
TOOLCHAINS = {
    "esp32c6": ("riscv32-esp-elf", "riscv32-esp-elf"),
    "esp32s3": ("xtensa-esp32s3-elf", "xtensa-esp-elf"),
}


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def check_release(tag):
    release = re.fullmatch(r"v(\d+)\.(\d+)(?:\.(\d+))?(-.*)?", tag)
    if not release:
        sys.exit(f"Unrecognized ESP-IDF version {tag}. Activate a stable release.")
    version = tuple(map(int, release.groups(default="0")[:3]))
    if version < STABLE or (version == STABLE and release[4]):
        sys.exit(f"Activate the latest stable ESP-IDF (at least {REFERENCE}) in a fresh shell.")
    if release[4]:
        reason = os.getenv("ESP_IDF_PREVIEW_FEATURE", "").strip()
        if not reason:
            sys.exit("For a required prerelease, name the missing feature in ESP_IDF_PREVIEW_FEATURE.")
        print(f"Preview feature: {reason}")


def environment(target):
    sdk = Path(os.environ.get("IDF_PATH", "")).resolve()
    if Path(shutil.which("idf.py") or "").resolve() != sdk / "tools/idf.py":
        sys.exit("Activate ESP-IDF in a fresh shell. IDF_PATH and idf.py must match.")
    tag = output("idf.py", "--version").removeprefix("ESP-IDF ")
    print(f"ESP-IDF {tag} · {sdk}")
    if target == "latest":
        with urlopen("https://api.github.com/repos/espressif/esp-idf/releases/latest", timeout=15) as response:
            latest = json.load(response)["tag_name"]
        print(f"Espressif's latest stable release is {latest}.")
        if tag != latest:
            sys.exit(f"Active SDK {tag} differs from {latest}.")
        return

    check_release(tag)
    if target in TOOLCHAINS or target == "modules":
        tools = json.loads((sdk / "tools/tools.json").read_text())["tools"]
        for chip in TOOLCHAINS if target == "modules" else [target]:
            prefix, name = TOOLCHAINS[chip]
            tool = next(t for t in tools if t["name"] == name)
            expected = next(v["name"] for v in tool["versions"] if v["status"] == "recommended")
            for suffix in ("gcc", "g++"):
                driver = prefix + "-" + suffix
                if expected not in output(driver, "--version"):
                    sys.exit(f"{driver} must match the active SDK's {expected}.")
            print(f"{chip} · {expected}")
    return sdk, tag


def check_cache(build, target, sdk, tag):
    cache = build / "CMakeCache.txt"
    if not cache.exists():
        return
    settings = dict(re.findall(r"^(\w+):\w+=(.*)$", cache.read_text(), re.MULTILINE))
    expected = {
        "IDF_TARGET": target,
        "CMAKE_CACHEFILE_DIR": str(build),
        "CMAKE_COMMAND": shutil.which("cmake"),
        "PYTHON": shutil.which("python"),
    }
    stale = [key for key, value in expected.items() if settings.get(key) != value]
    version = ".".join(settings.get(f"CMAKE_CACHE_{part}_VERSION", "")
                       for part in ("MAJOR", "MINOR", "PATCH"))
    if version != output("cmake", "--version").split()[2]:
        stale.append("CMake version")
    metadata = build / "project_description.json"
    info = json.loads(metadata.read_text()) if metadata.is_file() else {}
    if info.get("idf_path") != str(sdk) or info.get("git_revision") != tag:
        stale.append("ESP-IDF")
    if target in TOOLCHAINS and info.get("c_compiler") != shutil.which(TOOLCHAINS[target][0] + "-gcc"):
        stale.append("compiler")
    if stale:
        sys.exit(f"Stale build ({', '.join(stale)}). Move {build} aside and run again.")


def arguments(command, directory):
    for arg in shlex.split(command):
        if arg.startswith("@"):
            yield from arguments((directory / arg[1:]).read_text(), directory)
        else:
            yield arg


def check_flags(build, profile=None):
    sdk = Path(os.environ["IDF_PATH"]).resolve()
    checked = set()
    optimized = set()
    for entry in json.loads((build / "compile_commands.json").read_text()):
        source = Path(entry["file"])
        # Check the project's own code and one SDK C file shared by all builds.
        if source.suffix not in (".c", ".cpp") or source.name.startswith("project_elf_src_"):
            continue
        if source.is_relative_to(sdk) and source.name != "esp_err_to_name.c":
            continue
        args = list(arguments(entry["command"], Path(entry["directory"])))
        if profile:
            hot = source.name in {"parse.cpp", "recorder.cpp"}
            expected = "-O2" if profile == "speed" or (profile == "selective" and hot) else "-Os"
            effective = next((a for a in reversed(args) if a.startswith("-O")), None)
            if effective != expected:
                sys.exit(f"{source}: effective optimization {effective}, expected {expected}.")
            optimized.add(source.name)
        if build.name in TOOLCHAINS:
            driver = TOOLCHAINS[build.name][0] + ("-g++" if source.suffix == ".cpp" else "-gcc")
            if shutil.which(driver) not in args:
                sys.exit(f"{source}: expected the active {driver}.")
        mode = next((a for a in reversed(args) if a.startswith("-std=")), None)
        required = "-std=gnu++26" if source.suffix == ".cpp" else "-std=gnu23"
        if mode != required:
            sys.exit(f"{source}: effective mode {mode}, expected {required}.")
        if source.suffix == ".cpp":
            for feature in ("rtti", "exceptions"):
                off = "-fno-" + feature
                if next((a for a in reversed(args) if a in (off, "-f" + feature)), None) != off:
                    sys.exit(f"{source}: expected {off}.")
        checked.add(mode)
    if len(checked) != 2:
        sys.exit(f"Missing C or C++ compile commands in {build}.")
    if profile and not {"parse.cpp", "recorder.cpp", "main.cpp", "probe.cpp"} <= optimized:
        sys.exit(f"Missing board compile commands in {build}.")
    print(f"{build}: GNU C++26, GNU C23, exceptions and RTTI off")


if __name__ == "__main__":
    action, *paths = sys.argv[1:]
    try:
        if action == "reference":
            print(REFERENCE)
        elif action == "board-flags":
            check_flags(Path(paths[0]).resolve(), paths[1])
        elif action == "flags":
            for path in paths:
                check_flags(Path(path).resolve())
        else:
            active = environment(action)
            for path in paths:
                check_cache(Path(path).resolve(), action, *active)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        sys.exit(f"SDK check failed: {error}")
