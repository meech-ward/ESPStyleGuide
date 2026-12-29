"""A stalled upload worker should skip only reading 4 when its two slots fill."""
from serve_mixed import SensorSamples
from serve import main


class StallSamples(SensorSamples):
    expected = (1, 2, 3, 5)
    busy_at = None
    delay_at = None
    oversized_at = None


if __name__ == "__main__":
    main(StallSamples(), refused=0, description=__doc__)
