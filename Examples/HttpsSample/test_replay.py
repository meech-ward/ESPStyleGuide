"""Check that individual edits fail independently of the saved checksums."""
import re

from replay import IMAGES, pair, transcripts


def changes(text):
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        yield "".join(lines[:i] + lines[i+1:])
        yield "".join(lines[:i] + [line] + lines[i:])
    for word in re.finditer(r"[A-Za-z_]+|-?\d+", text):
        replace = str(int(word[0]) + 1) if word[0][-1].isdigit() else "changed"
        yield text[:word.start()] + replace + text[word.end():]


def test():
    count = 0
    for name in IMAGES:
        original = transcripts(name)
        pair(name, *original)
        for side, source in enumerate(original):
            for altered in changes(source):
                trial = list(original)
                trial[side] = altered
                try:
                    pair(name, *trial)
                except ValueError:
                    count += 1
                    continue
                raise AssertionError(f"accepted changed transcript in {name}, side {side}")
    print(f"HTTPS replay rejected {count} individual edits.")


if __name__ == "__main__":
    test()
