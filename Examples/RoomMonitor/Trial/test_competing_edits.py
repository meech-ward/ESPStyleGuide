"""Cross-check the recorded Room Monitor writers and browser drafts offline."""
import json
from pathlib import Path
import re
import unittest

from ble import compare_edits
from report import BLE, PANEL, READ, SAMPLE, WEB, monitor
from views import compare_views


def lines(name):
    return (Path(__file__).parent / name).read_text().splitlines()


class CompetingEdits(unittest.TestCase):
    def trial(self, name, expected):
        """Match each service result to its preceding USB sample, in log order."""
        trace = lines(f"{name}/monitor.txt")
        boot, _, _ = monitor(trace)
        samples, events = {}, []
        seq = 0
        for line in trace:
            if row := SAMPLE.fullmatch(line):
                seq = int(row[1])
                samples[seq] = (int(row[6]), int(row[7]), int(row[3]))
            elif row := WEB.fullmatch(line) or BLE.fullmatch(line):
                events.append((seq, row[1]))
        self.assertEqual(events, expected, name)
        return boot, samples, trace

    def test_browser_revisions(self):
        for name, limits in (("clean", [1000]), ("mixed", [900, 1100, 400, 0, 1000])):
            trace = lines(f"{name}/monitor.txt")
            boot, _, _ = monitor(trace)
            views = lines(f"{name}/views.jsonl")
            compare_views(trace, boot, views)
            # Several edits can land between conversions. Count successful writes
            # against the last sample, including revision four with no USB sample.
            revision, windows = 1, {}
            for line in trace:
                if row := SAMPLE.fullmatch(line):
                    seq = int(row[1])
                    self.assertEqual((int(row[6]), int(row[7])), (revision, limits[revision - 1]))
                    windows[seq] = {revision}
                elif line.startswith(("WEB edit result=saved ", "BLE edit att=0 ")):
                    revision += 1
                    windows[seq].add(revision)
            self.assertEqual(revision, len(limits))
            seen = {390: set(), 1250: set()}
            for view in map(json.loads, views):
                current = int(view["revision"])
                self.assertIn(current, windows[int(view["reading"].split("#")[1])])
                seen[view["width"]].add(current)
            for observed in seen.values():
                self.assertEqual(observed, set(range(1, revision + 1)))
            if name == "clean":
                self.assertFalse(any(line.startswith(("WEB edit", "BLE edit")) for line in trace))

    def test_mixed_winners(self):
        boot, samples, trace = self.trial("mixed", [
            (8, "saved"), (8, "129"), (8, "128"), (9, "0"), (9, "conflict"), (12, "0"), (12, "0")])
        console = lines("mixed/console.txt")
        compare_edits(trace, console)
        reads = [dict(field.split("=") for field in line.split()[1:])
                 for line in console if READ.fullmatch(line)]
        self.assertTrue(all(r["boot"] == boot for r in reads))
        for seq, name, mode, target, result in ((8, "web-first", "fresh", 1100, "saved"),
                                                (9, "ble-first", "stale", 700, "conflict")):
            old, limit, _ = samples[seq]
            new, winner, _ = samples[seq + 1]
            self.assertEqual((old, new, winner), (1, 2, 1100) if seq == 8 else (2, 3, 400))
            self.assertTrue(any((r["revision"], r["limit"], r["latest"]) ==
                                (str(new), str(winner), "conflict") for r in reads))
            state = f"rev={new} limit={winner}"
            expected = [f"READY boot={boot} rev={old} limit={limit} mode={mode}"]
            if mode == "stale":
                expected.append(f"OBSERVED {state}")
            expected += [f"SEND SET {boot} {old} {target}", f"REPLY result={result} {state}",
                         f"PASS boot={boot} {state} latest={result}"]
            actual = lines(f"clients/{name}.txt")
            self.assertRegex(actual[-2], r" round_trip_us=[1-9]\d*$")
            actual[-2] = actual[-2].rsplit(" ", 1)[0]
            self.assertEqual(actual, expected)

    def test_two_web_writers(self):
        for name, seq in (("warm", 6), ("pressure", 12)):
            trace = lines(f"{name}/monitor.txt")
            boot, _, _ = monitor(trace)
            edits = lines(f"clients/{name}.edits.txt")
            self.assertEqual(edits[1], f"boot={boot} initial_limit=1000 revision=1")
            replies = [re.sub(r" round_trip_us=[1-9]\d*$", "", line) for line in edits
                       if line.startswith(("send ", "result="))]
            self.assertEqual(replies, [
                f"send SET {boot} 1 0", f"result=saved rev=2 limit=0 seq={seq} warning=disabled",
                f"send SET {boot} 1 5000", f"result=conflict rev=2 limit=0 seq={seq} warning=disabled",
                f"send SET {boot} 2 400", f"result=saved rev=3 limit=400 seq={seq} warning=awaiting",
                f"send SET {boot} 3 1000", f"result=saved rev=4 limit=1000 seq={seq + 2} warning=awaiting"])
            samples = {int(r[1]): r for line in trace if (r := SAMPLE.fullmatch(line))}
            for i, state in enumerate(("pending", "active"), 1):
                row = samples[seq + i]
                self.assertEqual((row[6], row[7], row[8]), ("3", "400", str(i)))
                self.assertTrue(any(f"left={seq+i} right={seq+i} rev=3 ppm={row[3]} warning={state} streak={i} "
                                    in line for line in edits))
            self.assertEqual(samples[seq + 3].groups()[5:7], ("4", "1000"))

    def test_reused_revision_and_restore(self):
        old, steady, _ = self.trial("steady", [])
        boot, before, _ = self.trial("pressure", [(4, "conflict"), (12, "saved"), (12, "conflict"),
                                                  (12, "saved"), (14, "saved"), (75, "saved")])
        new, after, _ = self.trial("restore", [(1, "saved")])
        self.assertEqual(len({old, boot, new}), 3)
        for sample in (steady[1], before[4], before[5]):
            self.assertEqual(sample[:2], (1, 1000))
        reply = f"response boot={boot} revision=1 limit=1000"
        self.assertEqual(lines("clients/pressure.conflict.txt"), [
            "request GET", f"{reply} result=none latest=none sequence=4",
            f"request SET {old} 1 920", f"{reply} result=conflict latest=conflict sequence=4",
            "request GET", f"{reply} result=none latest=conflict sequence=4",
            "PASS  Reused revision, previous boot rejected"])

        self.assertEqual([row[:2] for row in (before[75], before[76], before[max(before)], after[1], after[2])],
                         [(4, 1000), (5, 925), (5, 925), (1, 925), (2, 1000)])
        self.assertEqual(lines("clients/restore.txt")[1:], [
            *[f"boot={boot} revision=4 In use · 1000 ppm"] * 2,
            "original=1000 target=925", f"sent SET {boot} 4 925", "draft=785 save=disabled",
            *[f"boot={boot} revision=5 In use · 925 ppm"] * 2,
            "READY restart and reprovision the monitor at the same address",
            *[f"boot={new} revision=1 In use · 925 ppm"] * 2,
            "draft=790 save=disabled", "draft=800 save=disabled", f"sent SET {new} 1 1000",
            *[f"boot={new} revision=2 In use · 1000 ppm"] * 2,
            "PASS  Two saves, three stale drafts, restored limit=1000"])

    def test_stale_drafts(self):
        warm, first, _ = self.trial("warm", [(6, "saved"), (6, "conflict"), (6, "saved"), (8, "saved")])
        steady, second, trace = self.trial("steady", [])
        self.assertNotEqual(warm, steady)
        self.assertIn("WIFI drop=ESP_OK", trace)
        rows = lines("clients/drafts.txt")
        self.assertEqual(rows[1], "Drafts ready")
        seen = [[], []]
        # The panel log crosses the reset and covers three warm readings
        # beyond the end of the monitor USB log.
        panel = {}
        for line in lines("steady/panel.txt"):
            row = PANEL.fullmatch(line)
            if row and row[1] == "LIVE" and row[5] == warm and int(row[2]) > max(first):
                seq, ppm = int(row[2]), int(row[6])
                self.assertEqual(panel.setdefault(seq, ppm), ppm)
        self.assertEqual(set(panel), {39, 40, 41})
        for line in rows[2:]:
            _, page, status, text = line.split(" ", 3)
            index = int(page)
            boot = text.split()[-1]
            stale = boot == steady
            live = status == "Connected"
            seq, ppm = map(int, re.search(r"#(\d+) +(\d+) ", text).groups())
            seen[index].append((boot, seq, status))
            if not stale and seq in panel:
                self.assertEqual(panel[seq], ppm)
            else:
                sample = (second if stale else first)[seq]
                self.assertEqual(sample, (1 if stale else 4, 1000, ppm))
            label, limit = ("Sample", "In use") if live else ("Last reading", "Last limit")
            message = "Settings changed. Use current before editing." if stale else ""
            self.assertEqual(text, f"{label} #{seq}  {ppm} {limit} · 1000 ppm {message} "
                                   f"{stale or not live} {790 + 10 * index} {boot}")
        for index, events in enumerate(seen):
            expected = [(warm, n, "Connected") for n in range(26, 42)]
            expected.append((warm, 41, "Reconnecting"))
            if index:
                expected.append((warm, 41, "Refreshing"))
            expected.extend((steady, n, "Connected") for n in range(1, 19))
            expected.extend((steady, 18, status) for status in ("Reconnecting", "Refreshing"))
            expected.extend((steady, n, "Connected") for n in range(19, 41 + index))
            self.assertEqual(events, expected)


if __name__ == "__main__":
    unittest.main()
