"""Five SCD40 readings over HTTPS on the private Pi bench."""
from pathlib import Path
import re
import sys

# Copy the two scripts together to the Pi. In the workspace use the original fixture.
if not Path(__file__).with_name("serve.py").is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "../../../HttpsSample"))
from serve import Samples, main


class SensorSamples(Samples):
    def __init__(self):
        super().__init__()
        self.observed = {}

    def fields(self, seq, payload):
        match = re.fullmatch(rb"([1-9][0-9]*) ([1-9][0-9]{0,4})\n", payload)
        if not match or int(match[1]) != seq or seq > self.expected[-1] or int(match[2]) > 65535:
            raise ValueError("expected sequence and positive uint16 ppm")
        ppm = int(match[2])
        # Check every retry, including a 503 before the first write.
        if self.observed.setdefault(seq, ppm) != ppm:
            raise ValueError("reading changed between attempts")
        return f"seq={seq} ppm={ppm}"


if __name__ == "__main__":
    main(SensorSamples(), refused=0, description=__doc__)
