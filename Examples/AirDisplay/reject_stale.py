"""Keep the old C6 failure as a regression test for the fixture oracle."""
from pathlib import Path

from replay import capture, fixture

text = Path(__file__).with_name("results-fixture.txt").read_text()
rows, _ = capture(text)
if len(rows) != 70:
    raise ValueError("Incomplete original recording")
for start in (14, 28, 42):
    row = rows[start]
    if row != ("WAITING", 1, 1, "82bb1d6e"):
        raise ValueError(f"Unexpected recorded failure at poll {start + 1}")
    try:
        list(fixture("", rows[start:start + 14], 1, 0, legacy=True))
    except ValueError as error:
        if "expected ('WAITING', 0)" not in str(error):
            raise
    else:
        raise ValueError("Fixture accepted a retained value after EMPTY")
print("All three stale WAITING frames in the original recording were rejected.")
