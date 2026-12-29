"""Check the handbook's inline links, ATX heading anchors and marked source excerpts offline."""
from functools import cache
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit


PAGES = ("README.md", "AGENTS.md", "STYLE_GUIDE.md", "Handbook.md", "ESP_IDF.md",
         "CONTRIBUTING.md", "CHANGELOG.md")
TREES = ("Hardware", "Cpp", "Idf", "Examples", "Research", "ESPStateLab", "ESPStorageLab", "skills")
SKIP = {"work", "build", "managed_components", "__pycache__"}
# Inline destinations can include one pair of parentheses or a <path with spaces>.
LINK = re.compile(r"\[([^\]]*)\]\(\s*(<[^>]+>|(?:[^()\s]|\([^()]*\))+)(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"\s*(`{3,}|~{3,})")
EXCERPT = re.compile(r"\s*<!--\s*excerpt:\s*(.*?)\s*-->\s*")


def pages(root):
    for name in PAGES:
        yield root / name
    for tree in TREES:
        for folder, dirs, files in os.walk(root / tree):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
            for name in sorted(files):
                if name.endswith(".md"):
                    yield Path(folder) / name


def closes(line, fence):
    marker = FENCE.match(line)
    return marker and marker[1].startswith(fence) and not line[marker.end():].strip()


def prose(lines):
    fence = ""
    for number, line in enumerate(lines, 1):
        if fence:
            if closes(line, fence):
                fence = ""
        elif marker := FENCE.match(line):
            fence = marker[1]
        else:
            yield number, line


def headings(path):
    anchors = set()
    for _, line in prose(path.read_text(encoding="utf-8").splitlines()):
        match = re.match(r" {0,3}#{1,6}\s+(.+)", line)
        if match:
            text = re.sub(r"\s+#+\s*$", "", match[1])
            title = LINK.sub(r"\1", text).strip().lower()
            base = re.sub(r"[^\w -]", "", title).replace(" ", "-")
            slug = base
            counter = 0
            while slug in anchors:
                counter += 1
                slug = f"{base}-{counter}"
            anchors.add(slug)
    return anchors


def check_excerpt(root, path, lines, start):
    if start >= len(lines) or not (fence := FENCE.match(lines[start])):
        return "expected a code fence immediately after excerpt marker"
    for end in range(start + 1, len(lines)):
        if closes(lines[end], fence[1]):
            break
    else:
        return "unclosed excerpt fence"
    if not path.is_relative_to(root):
        return "outside workspace"
    if not path.is_file():
        return "missing excerpt source"

    def block(rows):
        # Match whole consecutive lines, allowing indentation to change.
        return "\n" + "\n".join(row.lstrip() for row in rows) + "\n"

    excerpt = block(lines[start + 1:end])
    if not excerpt.strip():
        return "empty excerpt"
    try:
        source = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return "cannot read excerpt source as UTF-8"
    if excerpt not in block(source):
        return "excerpt differs from source"


def check(root):
    root = Path(root).resolve()
    anchors = cache(headings)
    errors = []
    links = 0
    for page in pages(root):
        source = page.relative_to(root)
        if not page.is_file():
            errors.append(f"{source} missing page")
            continue
        lines = page.read_text(encoding="utf-8").splitlines()
        for number, line in prose(lines):
            if marker := EXCERPT.fullmatch(line):
                path = (page.parent / marker[1]).resolve()
                problem = check_excerpt(root, path, lines, number)
                if problem:
                    errors.append(f"{source}:{number}  {marker[1]}  {problem}")
                continue
            for match in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
                target = match[2].strip("<>")
                url = urlsplit(target)
                if url.scheme or url.netloc:
                    continue
                links += 1
                path = (page.parent / unquote(url.path)).resolve() if url.path else page
                where = f"{source}:{number}  {target}"
                if not path.is_relative_to(root):
                    errors.append(f"{where}  outside workspace")
                elif not path.exists():
                    errors.append(f"{where}  missing target")
                elif url.fragment and path.suffix.lower() == ".md" and unquote(url.fragment) not in anchors(path):
                    errors.append(f"{where}  missing heading")
    return links, errors


if __name__ == "__main__":
    count, errors = check(Path(__file__).resolve().parents[1])
    if errors:
        sys.exit("\n".join(errors))
    print(f"Handbook passed. {count} local links checked.")
