# Evaluate normal command/recording delays at the Pi, using the public example.
import sys
import threading
from exercise import Client, fields, latest, masked, require
from time import monotonic, sleep

def measure(host, phase, pause):
    with Client(host) as peer:
        peer.expect("SET 1 50", "APPLIED seq=1 percent=50 pin=0")
        packet = masked("STATE")
        if phase == "reader":
            peer.socket.sendall(packet)
        else:
            peer.socket.sendall(packet[:-2])
        # Observe HTTP from a separate client at a known position in the pause.
        samples = []
        def poll():
            sleep(0.10)
            start = monotonic()
            reading = fields(latest(host), "SAMPLE")
            samples.append((int(reading["seq"]), (monotonic() - start) * 1000))
        thread = threading.Thread(target=poll)
        thread.start()
        sleep(pause)
        closed = False
        try:
            if phase == "sender":
                peer.socket.sendall(packet[-2:])
            fields(peer.read(), "STATE")
        except (ConnectionError, RuntimeError) as error:
            if not isinstance(error, ConnectionError) and str(error) != "bad response b''":
                raise
            closed = True
        thread.join()
        require(len(samples) == 1, "no observation")
        sequence, elapsed = samples[0]
        if closed:
            with Client(host) as fresh:
                current = fresh.status("STATE")
        else:
            current = peer.status("STATE")
        require(current["pin"] == "1" and 250 <= int(current["expiry_ms"]) < 400, current)
        print(f"OBS phase={phase} pause_ms={pause*1000:.0f} seq={sequence} "
              f"snapshot_ms={elapsed:.2f} closed={int(closed)} pin_after={current['pin']} expiry_ms={current['expiry_ms']}")

if __name__ == "__main__":
    target = sys.argv[1]
    for trial in range(3):
        for phase, pause in (("reader", 1.5), ("sender", 0.4), ("sender", 1.5)):
            measure(target, phase, pause)
