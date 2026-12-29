"""Exercise the station over loopback with a deterministic conversion clock."""
from contextlib import redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import unittest
from unittest.mock import patch

from station_fixture import Handler, Server, Station
from validate_station import validate


def get(server, path="/latest"):
    client = HTTPConnection(*server.server_address, timeout=2)
    try:
        client.request("GET", path)
        server.handle_request()
        reply = client.getresponse()
        return reply.status, reply.read().decode("ascii")
    finally:
        client.close()


class StationTests(unittest.TestCase):
    def test_scenario(self):
        log = StringIO()
        ticks = (n * 1_000_000_000 for n in range(72))
        with Server(("127.0.0.1", 0), Handler) as server, redirect_stdout(log):
            server.station = Station()
            self.assertEqual(get(server, "/")[0], 404)
            self.assertEqual(server.station.count, 0)
            with patch("station_fixture.monotonic_ns", side_effect=ticks):
                replies = {n: get(server) for n in range(1, 73)}
        self.assertNotIn("127.0.0.1", log.getvalue())
        lines = log.getvalue().splitlines()
        self.assertEqual(len(lines), 72)
        states = (["LIVE"] * 15 + ["SENSOR"] * 5 + ["LIVE"] * 2 + ["STALE"] * 10 +
                  ["OFFLINE"] * 4 + ["LIVE"] * 12 + ["WAITING"] * 4 + ["LIVE"] * 20)
        for n, state in enumerate(states, 1):
            code = 503 if state == "OFFLINE" else 200
            self.assertEqual(replies[n][0], code)
            self.assertTrue(lines[n - 1].startswith(f"STATION request={n} status={code} state={state} "))
        retained = "SAMPLE boot=0123456789abcdef seq=3 ppm=812 temp_mc=21700 rh_milli=45800"
        for n in range(11, 33):
            error = 263 if 16 <= n <= 20 else 0
            self.assertEqual(replies[n][1], f"{retained} age_ms={(n - 11) * 1000} error={error}")
        self.assertIn("state=OFFLINE seq=3", lines[32])
        self.assertIn("boot=0123456789abcdef seq=4 ", replies[37][1])
        self.assertEqual(replies[49][1], "EMPTY error=0")
        self.assertEqual(replies[53][1], "SAMPLE boot=feedfacecafebeef seq=1 ppm=963 "
                         "temp_mc=23400 rh_milli=52100 age_ms=0 error=0")

    def test_live(self):
        station = Station(live=True)
        for offset, seq, age in [(0, 1, 0), (4999, 1, 4999), (5000, 2, 0), (22600, 5, 2600)]:
            status, _, expected = station.reply(123 + offset)
            self.assertEqual(status, 200)
            self.assertIn(f"state=LIVE seq={seq} age_ms={age} ", expected)
        for n in range(90):
            status, body, expected = station.reply(25000 + n * 1000)
            self.assertEqual(status, 200)
            self.assertIn("state=LIVE ", expected)
            self.assertIn("ppm=812 temp_mc=21700 rh_milli=45800", body)


def recording():
    station = Station()
    lines = ["FLASH verified elf=" + "1" * 64]
    observations = ["DISPLAY ready mode=spi port=8110 strip=4800",
                    "DISPLAY startup touch=ESP_OK rtc=ESP_OK draw_us=23000"]

    def draw(poll, state, seq, age):
        observations.append(f"DISPLAY state={state} seq={seq} age_s={age} page=0 draw_us=23000 "
                            f"hash=00000000 stack=4500 worker=4600 heap=280000 dma=250000 poll={poll}")

    draw(0, "WAITING", 0, 0)
    for n in range(1, 73):
        code, _, expected = station.reply(n * 1000)
        lines.append(f"STATION request={n} status={code} {expected}")
        fields = dict(item.split("=") for item in expected.split())
        # The extra request time lets the panel cross the threshold first.
        if n == 22:
            draw(n, "STALE", 3, 12)
        else:
            draw(n, fields["state"], fields["seq"], int(fields["age_ms"]) // 1000)
        if n == 15:
            draw(n, "LIVE", 3, 5)
    draw(73, "OFFLINE", 4, 5)
    return "\n".join(lines + observations)


class ReplayTests(unittest.TestCase):
    def test_panel(self):
        text = recording()
        self.assertEqual(validate(text), (73, "ESP_OK", "ESP_OK"))
        self.assertEqual(validate(text.rsplit("\n", 1)[0])[0], 72)
        full = text.replace("STATION request=1 ", "STATION ready port=8110 polls=72\nSTATION request=1 ", 1)
        self.assertEqual(validate(full)[0], 73)

    def test_damage(self):
        text = recording()
        for before, after in [
            ("FLASH verified", "FLASH failed"),
            ("request=14 ", "request=13 "),
            ("request=35 status=503", "request=35 status=200"),
            ("age_ms=1000 boot=", "age_ms=0 boot="),
            ("boot=feedfacecafebeef", "boot=0123456789abcdef"),
            ("state=SENSOR seq=3 age_ms=5000", "state=SENSOR seq=4 age_ms=5000"),
            ("request=37 status=200 state=LIVE seq=4", "request=37 status=200 state=LIVE seq=3"),
            ("DISPLAY startup", "DISPLAY ready"),
            ("DISPLAY state=SENSOR seq=3", "DISPLAY state=LIVE seq=3"),
            ("state=LIVE seq=3 age_s=5", "state=LIVE seq=3 age_s=6"),
            ("seq=3 age_s=12", "seq=3 age_s=11"),
            ("DISPLAY state=OFFLINE seq=3", "DISPLAY state=OFFLINE seq=4"),
            ("age_s=0 page=0", "age_s=1 page=0"),
            ("DISPLAY state=STALE", "DISPLAY state=LIVE"),
            ("poll=47", "poll=49"),
            ("poll=25", "poll=25\nRebooting..."),
            ("DISPLAY state=OFFLINE seq=4", "DISPLAY state=LIVE seq=4"),
        ]:
            with self.subTest(before=before):
                self.assertIn(before, text)
                with self.assertRaises(ValueError):
                    validate(text.replace(before, after, 1))
        with self.assertRaises(ValueError):
            validate(text.rsplit("\n", 2)[0])


if __name__ == "__main__":
    unittest.main()
