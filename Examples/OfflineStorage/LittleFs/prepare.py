"""Stage the exact upstream littlefs sources and BSD license outside the project."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import ssl
import tarfile
from urllib.request import urlopen

root = Path(__file__).resolve().parents[3]
version = "2.11.3"
directory = root / "work/bench/room-live/littlefs" / f"littlefs-{version}"
files = {
    "lfs.c": "a36d6a095785ddea9571d541d68d3e4ef01d5b255a99d17d3f07fb6ea60ea132",
    "lfs.h": "b1befd7288d08815accc8f9af744c55686c0b9e3ac0061c32ceee38a1b3eb96d",
    "lfs_util.c": "f2fbde533670560434bd9f5a547174cc7c5a4670a02c47b4bd85180dced8b2ec",
    "lfs_util.h": "548d46aa524dc7449e16739286c1a422a52f9de727ff0be0c2ffc5593f5ca981",
    "LICENSE.md": "0cb4ff1daf5fdc1359c6a6ee3116092f08fc100c9d58b1b77ab17bfd801f856d",
}


def prepare():
    if not all((directory / name).is_file() for name in files):
        url = f"https://codeload.github.com/littlefs-project/littlefs/tar.gz/refs/tags/v{version}"
        with urlopen(url, timeout=30, context=ssl.create_default_context()) as response:
            data = response.read()
        with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
            directory.mkdir(exist_ok=True, parents=True)
            for name, expected in files.items():
                source = archive.extractfile(f"{directory.name}/{name}").read()
                if sha256(source).hexdigest() != expected:
                    raise SystemExit(f"Unexpected upstream {name}")
                (directory / name).write_bytes(source)
    for name, expected in files.items():
        if sha256((directory / name).read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Inspect changed file {directory / name}")
    print(directory)


if __name__ == "__main__":
    prepare()
