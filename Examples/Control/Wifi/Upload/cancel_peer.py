"""Commit 2 before the USB source clear. Expect new readings 4 and 5 after restoration."""
from serve_mixed import SensorSamples
from serve import main


class CancelSamples(SensorSamples):
    expected = (1, 2, 4, 5)
    busy_at = None
    delay_at = 2
    oversized_at = None


if __name__ == "__main__":
    main(CancelSamples(), refused=0, description=__doc__)
