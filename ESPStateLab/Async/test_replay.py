"""Keep measured claims fixed and fresh capture limits independent."""

from pathlib import Path
import tempfile
import unittest

from replay import images, replay


class RetryTiming(unittest.TestCase):
    def test_archived_and_new_captures(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "capture.txt"
            for chip, filename in (("esp32c6", "c6.txt"), ("esp32s3", "sense.txt")):
                rows = Path(__file__).with_name(filename).read_text().splitlines()
                changed = rows.copy()
                changed[1] = changed[1].replace("direct_us=", "direct_us=1")
                for mutation in (rows[1:], rows[:-1], changed):
                    with self.subTest(chip=chip), self.assertRaises(SystemExit):
                        path.write_text("\n".join(mutation))
                        replay(path, chip, images[chip])
                path.write_text("\n".join(changed[:3]))
                replay(path, chip, images[chip], archived=False)
                path.write_text("\n".join(changed[:2]))
                with self.assertRaises(SystemExit):
                    replay(path, chip, images[chip], archived=False)


if __name__ == "__main__":
    unittest.main()
