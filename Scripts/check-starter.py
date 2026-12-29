"""Exercise the README copy instructions with an empty home, optionally keeping the project for CI."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "Examples/Starter"
sys.path.insert(0, str(ROOT / "tools"))
from handbook import LINK, prose


def check_copy(project):
    for name in (".gitignore", "AGENTS.md", "README.md", "build.sh", "sdkconfig.defaults",
                 "CMakeLists.txt", "main/CMakeLists.txt", "main/main.cpp"):
        if not (project / name).is_file():
            raise SystemExit(f"Starter copy missing {name}")
    if not os.access(project / "build.sh", os.X_OK):
        raise SystemExit("Copied build.sh is not executable")

    for page in project.rglob("*.md"):
        for number, line in prose(page.read_text(encoding="utf-8").splitlines()):
            for link in LINK.finditer(line):
                url = urlsplit(link[2].strip("<>"))
                if url.scheme or url.netloc or not url.path:
                    continue
                path = (page.parent / unquote(url.path)).resolve()
                if not path.is_relative_to(project) or not path.exists():
                    raise SystemExit(f"{page.name}:{number} unavailable in starter copy: {link[2]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copy-to", type=Path, help="Leave the checked project in this new directory")
    args = parser.parse_args()
    readme = (STARTER / "README.md").read_text(encoding="utf-8")
    snippet = re.search(r"^```sh\n(dest=.*?)^```$", readme, re.M | re.S)
    # Only run the copy recipe. A missing fence must never sweep in other commands.
    if not snippet or not re.fullmatch(
        r'dest="\$HOME/Projects/my-xiao"\nmkdir -p "\$HOME/Projects" &&\n'
        r'mkdir "\$dest" &&\ncp -R (?:[A-Za-z.][A-Za-z0-9_.-]* )+"\$dest"\n', snippet[1]
    ):
        raise SystemExit("Missing or changed Starter copy instructions")
    with TemporaryDirectory(prefix="starter home ") as scratch:
        home = Path(scratch).resolve()
        subprocess.run(["sh", "-ec", snippet[1]], cwd=STARTER, check=True,
                       env={"HOME": str(home), "PATH": os.defpath})
        project = home / "Projects/my-xiao"
        check_copy(project)
        if args.copy_to:
            try:
                shutil.copytree(project, args.copy_to)
            except FileExistsError:
                parser.error(f"Destination already exists: {args.copy_to}")
    print("Starter copy passed file, executable and local link checks.")


if __name__ == "__main__":
    main()
