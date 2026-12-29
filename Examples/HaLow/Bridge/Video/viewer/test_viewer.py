"""Offline checks for the data, stale snapshot and rendered comparisons."""
import json
import re
import shutil
import subprocess
import unittest

from generate import DEADLINES, DELAYS, PAGE, late_commands, refresh


HTML = PAGE.read_text(encoding="utf-8")
DATA = HTML.split('id="runs">', 1)[1].split("</script>", 1)[0]
RUNS = json.loads(DATA)


class Viewer(unittest.TestCase):
    def test_snapshot(self):
        self.assertEqual(len(RUNS), 26)
        self.assertNotIn('"commands":', DATA)
        self.assertNotRegex(HTML, r'https?://|\b(?:src|href)=|\bfetch\(')
        for control, values in [("deadline", DEADLINES), ("delay", DELAYS)]:
            options = HTML.split(f'id="{control}">')[1].split("</select>")[0]
            self.assertEqual([int(v) for v in re.findall(r'value="(\d+)"', options)], list(values))
        self.assertEqual(refresh(HTML.replace(DATA, "{}")), HTML)

    def test_strict_command_deadline(self):
        # Scheduled at 25 and 75 ms. Exactly on deadline is allowed.
        self.assertEqual(late_commands([[0, 30000, 125000, 130000], [1, 80000, 175001, 178000]], 100), 1)
        self.assertEqual(RUNS["v-a-40-8-shared"]["missed"]["100"], 157)
        self.assertEqual(RUNS["v-b-40-8-split"]["missed"]["100"], 39)
        self.assertEqual(RUNS["v-a-40-1-shared"]["frames"], 80)
        for row in RUNS.values():
            missed = [row["missed"][str(d)] for d in DEADLINES]
            self.assertEqual(missed, sorted(missed, reverse=True))

    def test_audio(self):
        self.assertEqual(RUNS["mix-a-40-8-shared"]["played"]["80"], 78)
        self.assertEqual(RUNS["mix-b-40-8-shared"]["missing"], 2)
        self.assertEqual(RUNS["mix-a-24-8-shared"]["played"]["20"], 170)
        self.assertEqual(RUNS["mix-b-24-8-shared"]["played"]["20"], 144)
        for key, row in RUNS.items():
            if key.startswith("mix-"):
                played = [row["played"][str(d)] for d in DELAYS]
                self.assertEqual(played, sorted(played))
                self.assertLessEqual(played[-1] + row["missing"], 400)
            else:
                self.assertNotIn("played", row)

    @unittest.skipUnless(shutil.which("node"), "Node optional for testing the JS renderer")
    def test_chart(self):
        # Evaluate the pure renderer without loading a browser or mounting a DOM.
        functions = HTML.split("<script>", 1)[1].split("function mount()", 1)[0]
        test = """
const assert = require("node:assert/strict");
for (const kind of ["mix", "v"]) {
  for (const deadline of [25, 50, 100, 250, 500]) {
    for (const delay of [20, 40, 80, 160]) {
      const {chart, summary} = comparison(runs, kind, deadline, delay);
      assert.doesNotMatch(chart + summary, /undefined|NaN|Infinity/);
      assert.equal(chart.match(/<dl /g).length, kind === "mix" ? 12 : 14);
      const rows = Object.entries(runs).filter(([id]) => id.startsWith(kind + "-"));
      const widths = key => Array.from(chart.matchAll(
        new RegExp('<rect class="' + key + '" x="[0-9]+" width="([0-9]+)"', 'g')), m => Number(m[1]));
      assert.deepEqual(widths("over"), rows.map(([,r]) => r.missed[deadline]));
      const audio = rows.filter(([,r]) => r.played);
      assert.deepEqual(widths("on"), audio.map(([,r]) => r.played[delay]));
      assert.deepEqual(widths("missing"), audio.map(([,r]) => r.missing));
      assert.deepEqual(widths("late"), audio.map(([,r]) => 400 - r.missing - r.played[delay]));
    }
  }
}
const first = comparison(runs, "mix", "100", "80").summary;
for (const text of ["240 → 160", "316 → 0", "168 → 800"]) assert.ok(first.includes(text));
"""
        subprocess.run(["node", "-"], input=functions + "\nconst runs = " + DATA + ";\n" + test,
                       text=True, check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
