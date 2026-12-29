"""Receive twelve SCD40 readings while a separate recorder waits to catch up."""
from serve_mixed import SensorSamples
from serve import main


class HistorySamples(SensorSamples):
    expected = tuple(range(1, 13))
    busy_at = None
    delay_at = None
    oversized_at = None


if __name__ == "__main__":
    main(HistorySamples(), refused=0, description=__doc__)
