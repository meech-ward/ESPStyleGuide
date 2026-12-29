"""One host PUT to the same named TLS service as the C6 firmware."""
import http.client
import socket
import ssl


def put(address, port, ca_path, boot, sequence, time_ms, ppm, temp_mc, rh_milli):
    """Return after the matching receipt, raise on an unconfirmed or refused write."""
    context = ssl.create_default_context(cafile=str(ca_path))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    path = f"/samples/{boot:016x}/{sequence}"
    body = f"{time_ms} {ppm} {temp_mc} {rh_milli}\n".encode("ascii")
    expected = f"ACK {boot:016x} {sequence}\n".encode("ascii")
    connection = http.client.HTTPSConnection("telemetry.test", port, timeout=4, context=context)
    try:
        # Connect directly to the selected bench address and verify the service name.
        with socket.create_connection((address, port), timeout=4) as raw:
            connection.sock = context.wrap_socket(raw, server_hostname="telemetry.test")
            connection.request("PUT", path, body, {"Content-Type": "text/plain"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError(f"archive replied HTTP {response.status}")
                if (response.chunked or response.length != len(expected)
                        or response.read() != expected):
                    raise ValueError("unconfirmed archive write")
    except http.client.HTTPException as exc:
        raise OSError("incomplete archive reply") from exc
    finally:
        connection.close()
