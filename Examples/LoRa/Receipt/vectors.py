"""Independent, public test fixtures for the offline exercise."""
import hmac
from pathlib import Path
import struct
import sys


def frame(name, purpose):
    body = struct.pack(">2sBB6I", b"RC", 1, purpose, 11, 22, 3, 7, 1, 1)
    wire = body + hmac.digest(bytes(range(1, 33)), body, "sha256")
    lines = ["inline constexpr receipt::Frame " + name + "{"]
    for offset in range(0, len(wire), 10):
        lines.append("    " + ", ".join(f"0x{byte:02x}" for byte in wire[offset:offset+10]) + ",")
    return "\n".join([*lines, "};", ""])


expected = ('#pragma once\n\n#include "receipt.hpp"\n\n'
            '// Generated public fixtures from vectors.py.\nnamespace exercise {\n'
            + frame("reading_one", 1)
            + frame("committed_one", 2)
            + '}  // namespace exercise\n')
path = Path(__file__).parent / "main" / "vectors.hpp"
if sys.argv[1:] == ["--write"]:
    path.write_text(expected)
elif path.read_text() != expected:
    sys.exit("wire images differ from public fixtures")
