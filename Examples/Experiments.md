# Questions the examples should answer

[Setup](Hardware.md) · [Runnable cases](README.md#ready-to-run) · [Review log](../Research/README.md)

This is the experiment plan. The [example index](README.md#ready-to-run) links recorded results. The first three-board batch exercised the receiver, display rendering, BLE and media pipeline. The [longer history run](AirDisplay/README.md#longer-run-with-the-six-slot-sender) exposed a gap that the first short run missed. The numbers used to induce stalls, choose a frame size or set a timeout are test inputs. Record results separately for each hardware and firmware combination.

## 1. Sensor, display and authenticated history

**Which observations may be replaced?** Start with the [SCD4x reader](AirStation/README.md). Record elapsed time and a sequence before the first queue. Give the screen the newest reading, its age and a separate error indication. A failed read keeps the last successful value visibly stale. Keep every reading intended for history in a bounded queue with a documented overflow policy.

- Test a missing sensor at boot, pending conversions, a controller reset mid-conversion, equal readings, and CRC failure using the [driver replay](AirStation/DriverTest/README.md). A bad read must never become a valid zero.
- On a separate display board, start with color bars, orientation and touch targets. Then compare a small `esp_lcd` renderer using [GC9A01](https://components.espressif.com/components/espressif/esp_lcd_gc9a01) with LVGL if the UI needs widgets. Measure touch-to-redraw time and largest free DMA-capable block. A 240×240 RGB565 frame takes 115,200 bytes. Ten rows take 4,800 bytes before any second buffer.
- Replay ten numbered observations into a deliberately undersized queue. Disconnect the receiver and recover it. Confirm the UI stays live and reconcile accepted, pending, rejected and committed sample IDs. Count losses before and after buffering separately.

**Can a retry duplicate a reading?** Begin with a local receiver that can delay replies and simulate a committed write whose response never arrives. Keep acquisition independent of network waits. The first demo ends with a local history that can be reconciled against the sensor log.

The [two-C6 experiment](AirStation/History/scd40/README.md) used a real SCD40 for the ten-reading interruption. The Pi retried a committed item without duplicating it and the panel software observed all four readings lost from history. The operator confirmed the display looked correct. A [separate guided run](AirDisplay/README.md#guided-touch-and-color-check) checked five physical tap positions, a hold, a slide and primary color order.

[One SCD40 and three consumers](Control/Wifi/Coexist/README.md) run together. Use the combined profile to test active Wi-Fi loss, a paused recorder and a returning BLE subscriber. Reconcile each path independently. A recorded sample proves nothing about whether a display updated.

**What if a batch produces nothing?** The [recovery experiments](Control/Wifi/Recovery/README.md) start with good samples and compare the receiver, panel and BLE subscriber through a fault. Compare a [real unacknowledged I²C transfer](Control/Wifi/Recovery/Nack.md) with the ordinary sender. A timed software failure, an absent target address and a disconnected sensor exercise different paths.

The [four-consumer experiment](Control/Wifi/Upload/README.md) kept acquisition running while a worker waited for a reply, lost its destination and filled its queue. A second test filled only the recorder. [Compare all 27 readings](Control/Wifi/Upload/results/delivery.html) before deciding which delivery failures should affect the display.

**Does a persistent connection help?** Repeat the [960 GETs](AirDisplay/README.md#compare-new-and-persistent-connections) on the C6 panel with a one-second gap and the [192 HTTPS PUTs](OfflineStorage/Burst/README.md) on the C6 uploader with a backlog. One test saved round trips without improving typical request time. In the other, bounded reuse roughly halved total request time. Compare the server slot and live heap cost alongside latency. Interrupt a carried request and require a fresh connection before accepting its next response.

**What happens to old work after a reset?** [Recover the stopped queue](OfflineStorage/Snapshot/README.md), [repair the recorder without cycling Wi-Fi](OfflineStorage/Repair/README.md) and [trace the drain while BLE and the display keep reading](OfflineStorage/Backlog/README.md). A full queue and an obsolete destination both block new history. The two require different operator actions.

### Later, authenticated history

The [verified HTTPS experiment](HttpsSample/README.md) now covers the transport and one retry against a synthetic Pi service. Five distinct effects resulted from seven requests. The same request code now runs with a [real SCD40](Control/Wifi/Upload/README.md). [Room Monitor](OfflineStorage/Delivery/README.md) preserves the original key across boots and checks the recorder's receipt before releasing a local entry. A real account still needs enrollment and access rules. Prepare the [security review](../Research/README.md#dedicated-security-review) before introducing real accounts or private data.

Keep the Supabase experiment separate. When revisiting it, use an isolated test project and two identities. Start with [HTTPS Data API](https://supabase.com/docs/guides/api) requests from a dedicated worker. Validate the server certificate. Keep acquisition independent of name resolution, TLS, login and retry.

1. Use a [publishable project key](https://supabase.com/docs/guides/getting-started/api-keys) plus a scoped [Auth session](https://supabase.com/docs/guides/auth/sessions) for each test identity. A project key alone does not identify a device. Provision privately. Keep credentials and session material out of source, captures and logs. Never ship a secret or service-role key.
2. Use grants and [row-level security](https://supabase.com/docs/guides/database/postgres/row-level-security) tied to the authenticated identity and registered device. Check owner access and cross-owner denial. Decide whether each device acts on its own or is enrolled by a user before designing a permanent identity scheme.
3. Use a unique key such as `(device_id, recording_id, sequence)`. Assign it before enqueueing and preserve it across retries. A retry after a lost reply should create exactly one row. Confirm the row content from an independent reader. Test session renewal, offline startup, time synchronization, bounded retry and queue overflow.
4. Compare RAM-only buffering with persistent buffering only if readings must survive a reset. Measure writes, startup recovery and replay. A reboot test alone says nothing about an interrupted flash write.

Revisit a reusable ESP C++ Supabase library after the Python library is complete. At that point, compare the two clients' behavior on the same service tests. Keep the sensor, camera and radio examples independent of both libraries.

## 2. Camera and audio on the Sense

**Who owns the bytes when a peer slows down?** Start with no network or saved media. Read the actual camera PID, initialize PSRAM, capture JPEG at 320×240 and return every buffer. Verify image boundaries and count timeouts, bytes, frames acquired and frames returned. Use [Espressif's camera driver](https://github.com/espressif/esp32-camera) and try one versus two buffers. Record delivered frame age separately from capture FPS.

For audio, use [I2S0 PDM reception](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/api-reference/peripherals/i2s.html) and start with local level and byte counters. Mono 16-bit PCM at 16 kHz produces 32,000 bytes per second. A 20 ms block is 640 bytes. Compare the [synthetic stalls](AudioBuffer/README.md) with real delays, including a pause longer than the allocated buffer. Log DMA overruns, offered, delivered, buffered and discarded samples. Check the tail after stop. Avoid collecting intelligible audio during diagnostics.

| Session | Inject | Measure |
| --- | --- | --- |
| JPEG over a local binary WebSocket | Pause the receiver for 100, 500 and 2,000 ms, then disconnect | Frame age, dropped frames, time to first fresh frame, buffers returned |
| JPEG over TCP with viewer credits | Withhold credits while still reading, then separately stop reading with credits available | Time waiting for credit, time blocked on the socket, frame age on recovery and peak PSRAM |
| PCM over a separate connection | Delay connection setup, then pause reads and stop while full | Captured duration against clock, unaccounted samples, memory and drain time |
| Combined A/V | Process both together, then add a slow viewer | Audio gaps, timestamp drift, video age and minimum free internal heap versus isolated runs |
| Optional SD or Opus | Same input and output duration, slow writes | Write stall distribution, codec CPU cost, RAM, file completeness and final flush |

Keep a slow preview fresh by dropping old frames. Recording audio requires explicit gap accounting. Bound how long the producer can hold a driver buffer. Test copy-and-return against holding a frame until a send completes. Test disconnect and allocation failure on both paths. Start with local traffic. Consider [WebRTC](https://github.com/espressif/esp-webrtc-solution) for browser media and synchronized playback after checking the selected codec and SDK support.

### What keeps a preview fresh?

Use `ws-esp-cam/esp_livecam` for the WebSocket case. The [badge ESP sender](https://github.com/meech-ward/esp32-badge-video-streamer/blob/9b7a450d080a47dc8a52c983f029efcf98aca4ae/esp/components/video_tx/video_tx.cpp#L333-L376) uses framed TCP. One credit permits one JPEG. The sender waits for credit before it asks for a frame. The [camera grab function](https://github.com/meech-ward/esp32-badge-video-streamer/blob/9b7a450d080a47dc8a52c983f029efcf98aca4ae/esp/components/camera_source/camera_source.cpp#L533-L548) copies the JPEG into reusable PSRAM and returns the driver buffer before the socket can stall.

1. At the same resolution, quality and scene, compare one credit with four. Pause grants for 500 ms and resume. Measure time to the first fresh frame. Count JPEGs skipped for exceeding the viewer's size limit and verify that each skip preserves the credit and sequence number.
2. Repeat with the same credit policy over WebSocket to isolate transport cost. Then change only the buffer policy. Compare copy time and memory against the longest driver buffer hold and capture failures.
3. The ESP header records frame age **before** the send. Record receiver presentation delay separately. A successful write alone tells us nothing about when the viewer displayed the frame.

The reference [requires IDF 5.5.x](https://github.com/meech-ward/esp32-badge-video-streamer/blob/9b7a450d080a47dc8a52c983f029efcf98aca4ae/esp/main/idf_component.yml) and [modifies pinned camera sources](https://github.com/meech-ward/esp32-badge-video-streamer/blob/9b7a450d080a47dc8a52c983f029efcf98aca4ae/esp/components/camera_source/prepare_driver.py). Start the IDF 6 example with the stock camera driver. Reproduce a specific need before carrying over any driver changes. For audio, use `transcribe/pocket/firmware` for independent capture and `audio_recorder` for buffered storage.

## 3. Control, cancellation and physical outputs

[ConnectedLight](ConnectedLight/README.md) combines the [outbound WebSocket](SocketClient/README.md) with BLE and HTTP on a C6. A BLE hold survived a Wi-Fi interruption. Rebooting the remote S3 central with the LED on led to local expiry at 253 ms while the link still appeared connected. Test the output owner's own clock and record the external observation separately.

The [standalone timing comparison](SocketClient/README.md#small-commands-and-tcp_nodelay) and [BLE hold under traffic](ConnectedLight/Bench/README.md#traffic-during-a-local-hold) separate reply latency, time between accepted writes and expiry. Compare power and packet count at the same request rate before adopting a socket option for a battery project.

**When did the command take effect?** Run the [control model](Control/README.md) first. Reuse the same dial and command cases over the [IDF WebSocket server](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32s3/api-reference/protocols/esp_http_server.html#websocket-server) and [NimBLE GATT](https://docs.espressif.com/projects/esp-idf/en/v6.1.1/esp32c6/api-reference/bluetooth/nimble/index.html). Compare a length-framed TCP stream only if protocol overhead or an existing client warrants it. Test partial and combined reads. Add a WebRTC data channel only when a media session already exists.

Record receipt, acceptance, owner application and externally observed output. Compare round trips using one clock. Check duplicate, delayed, invalid, out-of-order and expired commands. Drop the link under load, reconnect and deliver a late callback from the old connection. No old command should reactivate the output. Check end-to-end delay before receipt separately from time spent in the local queue.

During timer shutdown, force a callback to be in progress. Exercise a bounded stop timeout and confirm the context survives until final release. For repeat restart tests, require a per-boot identifier. [The reference app](../Research/Board/main/main.cpp) reports reset reason, which can repeat. Its archived sessions changed from reason 11 to 3. A second identical reason alone cannot prove a fresh boot.

Use the display or an LED as the output until the real controller and independent stop behavior are understood. Measure the disable signal on boot, disconnect, expiry and reset before considering powered motion.

## 4. Alternate links and power

- **GNSS** — The [L76K bench](Gnss/README.md#s3-plus-on-the-bench) exercised fresh fixes, expiry and parser recovery while still receiving UART traffic. A [second four-minute observation](Gnss/README.md#a-second-four-minute-run) passed during radio testing on separate boards. Compare cold start and actual satellite loss separately. Retain timing and validity counters. Avoid recording coordinates in shared logs.
- **LoRa** — The [S3 and C6 pair](LoRa/Pair/README.md) exchanged twelve-byte numbered requests. Both handled a suppressed final reply without duplicate delivery. Both stopped on an unconfirmed request when the listener reset. The [persistent variant](LoRa/Delivery/README.md#eight-trials) reused the HaLow ledger on the same pair. A sender reboot after receiving a reply still produced two receipts for one effect. Keep raw point-to-point packets and Meshtastic interoperability as separate tests.
- **HaLow** — Both [Seeed hosts](Hardware.md#radio-decision) passed SPI and local UDP. The [US bench](HaLow/Link/README.md) verified numbered replies, acknowledged TCP transfers and recovery after AP resets. The [delivery test](HaLow/Delivery/README.md#six-runs-on-the-seeed-pair) kept the correct aggregate through lost acknowledgements and reboots of either or both S3s. Canadian startup requires compatible board data. With the appropriate antennas on both radios, compare identical payloads over conventional Wi-Fi and HaLow. Measure sustained delivery and jitter before trying camera preview. The [LILYGO pair](HaLow/Uart/results/README.md) carried small binary messages with retries and a fresh session after a modem error. Test the [RJ45 bridge](HaLow/Bridge/README.md) separately before attempting interoperability.
- **Sleep and buffering** — [Measure the first timer return](TimerWake/README.md), [wake the Wio](LoRa/Sleep/README.md) and [check the receive path](LoRa/PacketWake/README.md). A [stalled GNSS reader](Gnss/Backlog/README.md) shows why a successful read after a long gap can still be too old.
- **Battery** — Use the [meter procedure](../Hardware/Power.md#first-meter-run) and [offline calculator](Power/README.md) to measure idle, sensor warm-up, acquisition, join, TLS, upload, display refresh and sleep. Compare one upload per reading with batches. Report energy per delivered reading and worst observed peak current. A USB-connected debug session is a separate power condition.

## Evidence for a decision

Save firmware identity, exact hardware, input rate, queue size, test duration, losses by stage, latency distribution and worst observed stall. Use the same input for alternatives. Include stack headroom per relevant task, internal RAM, PSRAM and largest allocatable block. Each session should end with one explicit decision, the narrower case where it applies and a rerun condition.
