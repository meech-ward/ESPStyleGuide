"""Exercise the offline checks on a tiny temporary handbook."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import handbook


class HandbookTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        for page in handbook.PAGES:
            self.write(page, "")

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_targets_and_repeated_headings(self):
        self.write("Idf/HTTP client.md",
                   "## C++ and `TCP_NODELAY`? ##\n## Local\n## Local\n[jump](#local-1)\n")
        self.write("Examples/Composition/README.md",
                   "[`client`](../../Idf/HTTP%20client.md#c-and-tcp_nodelay)\n"
                   "[test](check.cpp#L5) [release](https://example.org/)\n")
        self.write("Examples/Composition/check.cpp", "")
        self.write("README.md", "[transport]( <Idf/HTTP client.md#local> )")
        self.assertEqual(handbook.check(self.root), (4, []))

    def test_errors_and_fences(self):
        self.write("README.md", "# Top\n[missing](page.md) [wrong](#sample)\n"
                   "  ````md\n## Sample\n  ```\n[illustration](sample.md)\n  ````\n"
                   "~~~\n[another](test.md)\n~~~\n`[example](link.md)`\n")
        self.write("Research/notes.md", "[stale](../README.md#old)\n")
        self.write("work/report.md", "[ignore](missing.md)")
        self.write("Cpp/.build/note.md", "[ignore](missing.md)")
        self.write("Cpp/managed_components/README.md", "[ignore](missing.md)")
        self.assertEqual(handbook.check(self.root), (3, [
            "README.md:2  page.md  missing target",
            "README.md:2  #sample  missing heading",
            "Research/notes.md:1  ../README.md#old  missing heading",
        ]))

    def test_hardware_chapter_links(self):
        self.write("Hardware/Power.md", "[sleep](Missing.md)\n")
        self.assertEqual(handbook.check(self.root), (1, [
            "Hardware/Power.md:1  Missing.md  missing target",
        ]))

    def test_examples_and_labs(self):
        for name in ("Examples/AirStation", "ESPStateLab/Async", "ESPStorageLab"):
            self.write(f"{name}/README.md", "[offline](#offline)\n## Offline\n")
        self.write("Examples/AirStation/build/README.md", "[ignore](missing.md)")
        self.assertEqual(handbook.check(self.root), (3, []))

    def test_relative_excerpt_and_unmarked_fences(self):
        self.write("Cpp/Examples/check.cpp", "void check() {\n  read();\n  send();\n}\n")
        self.write("Cpp/README.md",
                   "<!-- excerpt: Examples/check.cpp -->\n```cpp\nread();\nsend();\n```\n"
                   "~~~md\n<!-- excerpt: missing -->\n```cpp\nexample();\n```\n~~~\n"
                   "[back](../README.md)\n")
        self.assertEqual(handbook.check(self.root), (1, []))

    def test_excerpt_drift_and_bad_markers(self):
        self.write("check.cpp", "read();\nvalidate();\nsend();\n")
        (self.root / "binary").write_bytes(b"\xff")
        for name, body, problem in [
            ("check.cpp", "```cpp\nread();\nsend();\n```", "excerpt differs from source"),
            ("check.cpp", "~~~\nsend()\n~~~", "excerpt differs from source"),
            ("wrong.cpp", "~~~\nsend();\n~~~", "missing excerpt source"),
            ("binary", "~~~\nsend();\n~~~", "cannot read excerpt source as UTF-8"),
            ("../wrong.cpp", "~~~\nsend();\n~~~", "outside workspace"),
            ("check.cpp", "\n~~~\nsend();\n~~~", "expected a code fence immediately after excerpt marker"),
            ("check.cpp", "~~~\n~~~", "empty excerpt"),
            ("check.cpp", "~~~~\nsend();\n~~~", "unclosed excerpt fence"),
        ]:
            with self.subTest(name=name, body=body):
                self.write("README.md", f"# Guide\n<!-- excerpt: {name} -->\n{body}")
                self.assertEqual(handbook.check(self.root), (0, [f"README.md:2  {name}  {problem}"]))


if __name__ == "__main__":
    unittest.main()
