"""Close the meter port before ACK or mid-sample. Record the next session separately."""
import argparse
import base64
import json
import time

from powerbread import ACK, SAMPLE_SIZE, capture, inspect


class Interrupted(Exception):
    pass


class Recording:
    def __init__(self, port, cut):
        self.port = port
        self.cut = cut
        self.wire = bytearray()
        self.writes = []
        self.samples = 0

    def read(self, count):
        if self.cut == "sample" and self.samples == 10:
            self.wire.extend(self.port.read(11))
            self.port.close()
            raise Interrupted()
        data = self.port.read(count)
        self.wire.extend(data)
        # capture reads the first sample's four-byte header separately.
        if len(data) == count and count in (SAMPLE_SIZE - 4, SAMPLE_SIZE):
            self.samples += 1
        return data

    def write(self, data):
        if not self.port.is_open:
            return 0  # The interrupted reader's finally block cannot deliver STOP.
        if self.cut == "config" and data == ACK:
            self.port.close()
            raise Interrupted()
        self.writes.append([data.hex(), len(self.wire)])
        return self.port.write(data)


def record(path, cut=None):
    import serial

    start = time.monotonic()
    with serial.Serial(path, 115200, timeout=0.5, write_timeout=0.5, exclusive=True) as port:
        port.reset_input_buffer()
        trace = Recording(port, cut)
        try:
            inspect(capture(trace, 21))
            status = "read"
        except Interrupted:
            status = "cut"
        except (TimeoutError, ValueError) as error:
            status = str(error)
    return dict(status=status, ms=round((time.monotonic() - start) * 1000),
                writes=trace.writes, wire=base64.b64encode(trace.wire).decode("ascii"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="verified PowerBread v3 USB port")
    args = parser.parse_args()
    failures = 0
    for trial in range(1, 6):
        for delay in (0, 600, 1200, 1800):
            for cut in ("sample", "config"):
                first = record(args.port, cut)
                time.sleep(delay / 1000)
                second = record(args.port)
                row = dict(trial=trial, delay=delay, cut=cut, first=first, second=second)
                if second["status"] != "read":
                    row["retry"] = record(args.port)
                print(json.dumps(row), flush=True)
                if first["status"] != "cut" or second["status"] != "read":
                    failures += 1
    if failures:
        raise SystemExit(f"{failures} incomplete trials, retain the log")


if __name__ == "__main__":
    main()
