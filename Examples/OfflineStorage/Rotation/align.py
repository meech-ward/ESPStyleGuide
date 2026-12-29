"""Bracket flash operations on a client's monotonic clock. All times are in microseconds."""
from collections import defaultdict
from math import inf

PPM = 1_000_000
NEAR = 2_000_000


def correlate(start_us, end_us, observations, *, slack_ppm=1000):
    """Return inclusive client bounds for the two ends of a C6 operation.

    Each row is (request start, reply end, device stamp, stamp resolution).
    Assume one boot and a client clock advancing by 1 ± slack_ppm / 1e6
    per device microsecond. Its rate can vary within that range.
    """
    if not all(type(n) is int for n in (start_us, end_us, slack_ppm)) or not (
            0 <= start_us < end_us and 0 <= slack_ppm < PPM):
        raise ValueError("invalid device interval or clock tolerance")
    windows = defaultdict(lambda: [-inf, inf])
    edges = [start_us, end_us]
    nearby = [False, False]
    for row in observations:
        if not isinstance(row, (tuple, list)) or len(row) != 4 or not all(type(n) is int for n in row):
            raise ValueError("expected four integers per observation")
        sent, received, stamp, resolution = row
        if sent > received or stamp < 0 or resolution not in (1, 1000):
            raise ValueError("invalid request interval, device stamp or resolution")
        last = stamp + resolution - 1
        close = [stamp <= edge + NEAR and last >= edge - NEAR for edge in edges]
        if not any(close):
            continue
        nearby = [a or b for a, b in zip(nearby, close)]
        # A floored stamp locates the reply somewhere in [stamp, last].
        # Its earliest device tick cannot follow receipt on the client,
        # and its last possible tick cannot precede the request.
        windows[stamp][1] = min(windows[stamp][1], received * PPM)
        windows[last][0] = max(windows[last][0], sent * PPM)
    if not all(nearby):
        raise ValueError("need a reply stamp within two seconds of each boundary")

    # Propagate both ways so later replies constrain earlier events too.
    # Work in millionths of a microsecond and round only the final bounds.
    points = sorted(set(windows).union(edges))
    slow, fast = PPM - slack_ppm, PPM + slack_ppm
    for order, lo, hi in ((points, slow, fast), (points[::-1], fast, slow)):
        for a, b in zip(order, order[1:]):
            previous, current = windows[a], windows[b]
            current[0] = max(current[0], previous[0] + lo * (b - a))
            current[1] = min(current[1], previous[1] + hi * (b - a))
            if current[0] > current[1]:
                raise ValueError("inconsistent clocks or reply stamps")
    first, final = windows[start_us], windows[end_us]
    return first[0] // PPM, -(-first[1] // PPM), final[0] // PPM, -(-final[1] // PPM)


def overlap(client_start_us, client_end_us, bounds):
    """Classify shared duration. Two intervals that just touch share no duration."""
    earliest_start, latest_start, earliest_end, latest_end = bounds
    if not all(type(n) is int for n in (client_start_us, client_end_us, *bounds)) or not (
            client_start_us < client_end_us and earliest_start <= latest_start <= latest_end
            and earliest_start <= earliest_end <= latest_end and earliest_start < latest_end):
        raise ValueError("invalid client interval or operation bounds")
    if client_end_us <= earliest_start or client_start_us >= latest_end:
        return "outside"
    if client_end_us > latest_start and client_start_us < earliest_end:
        return "overlap"
    return "uncertain"
