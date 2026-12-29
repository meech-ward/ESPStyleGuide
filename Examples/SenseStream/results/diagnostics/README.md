# Reproducing a stopped reader on one S3

The [loopback receiver](../../main/loopback.cpp) asks for 160 records and reads four previews, then sleeps for 500 ms. Neither sensor behavior nor send deadlines change between variants. The socket remains connected while capture continues. All tests below used the same local address, PSRAM and high-level protocol. The external Pi is absent from these runs.

The initial image passed the [TCP suite](loop-tcp-initial.txt). In the [WebSocket suite](loop-ws-initial.txt), the sender could not complete a payload. The receiver saw an incomplete record at index six. The firmware returned all 40 measured camera buffers, cancelled the session and subsequently ran a combined test. The client also left the final WebSocket CLOSE unread on successful runs. Receiving, answering and draining that handshake removed the spurious resets outside deliberate cancellation. It did **not** fix the slow-read failure.

A [full follow-up suite](loop8-WS.txt) with the close fix reported success despite a maximum slow-reader send time above 1.75 s and 32 replaced frames. Repeating just that case exposed the intermittent failure. This is why the count of repetitions and the loss totals accompany the pass count.

Two independent limits control different queues. The lwIP loopback interface limits pending packet buffers. TCP sockets separately limit the number of messages awaiting a read. With a 1,440-byte MSS the default 5,760-byte receive window fits four full-size segments. Separate short WebSocket headers and payloads can consume more entries before the window fills. See [IDF's mailbox setting](https://github.com/espressif/esp-idf/blob/v6.1.1/components/lwip/Kconfig#L711-L732). The tests vary each limit independently. They identify which setting helped this workload. They do not count internal retransmissions or queue failures directly.

For each comparison, use a fresh build directory and change only the indicated settings in a copy of `sdkconfig.loopback`. Existing `sdkconfig` files take precedence over changed defaults. Run the same `WS SLOW` command several times. Keep both USB failure and success transcripts.

| Build | Loopback packet limit | TCP receive mailbox | Isolated WS SLOW | Full suite |
| --- | ---: | ---: | --- | --- |
| Initial | 8 | 6 | — | [TCP passed](loop-tcp-initial.txt), [WS did not finish SLOW](loop-ws-initial.txt) |
| WebSocket close fix | 8 | 6 | [fail](loop8-slow-1.txt), [pass](loop8-slow-2.txt), [fail](loop8-slow-3.txt) | [WS passed](loop8-WS.txt) |
| Larger loopback queue | 16 | 6 | [fail](loop16-slow-1.txt), [pass](loop16-slow-2.txt), [fail](loop16-slow-3.txt) | [WS failed at SLOW](loop16-WS.txt) |
| Larger TCP receive mailbox | 8 | 16 | [10/10 complete](../loop-slow.txt) | [WS passed](../loop-ws.txt), [TCP passed](../loop-tcp.txt) |

With the close fix, each six-entry mailbox control failed twice in three isolated runs. Both successful trials still spent about 1.75 s sending one record, longer than the roughly 1.6 s acquisition window. In ten trials with a 16-entry mailbox the maximum send duration in each run ranged from 388,591 to 400,353 µs. All 400 acquired frames were returned, 317 arrived and 83 were replaced. The loopback test keeps the same 500 ms stop, receiver credits and one-second socket send timeout.

Keep 16 entries for this local receiver. It adds ten message slots per TCP receive mailbox and can retain more packet memory. The remote Pi has its own receive path. Keep the ESP's Wi-Fi build on the SDK default until there is evidence to change it there.

## Run the regression

Collect ten consecutive `WS SLOW` console responses into a single fresh text file, including each `LOOP transport=ws case=SLOW` line and its final status. Run `python3 Examples/SenseStream/replay.py --slow capture.txt` from the workspace root. This checks capture and receiver totals, loss under pressure, delivery after the fourth frame and the duration of the worst send. One send consuming an entire acquisition window fails the test even when a final summary reached the viewer. The [offline tests](../../test_verify.py) use a failed trial and a slow completion from the controls to exercise both failure paths.

## Measured loopback firmware

| Variant | Application bytes | ELF SHA-256 |
| --- | ---: | --- |
| Initial | 432,272 | `7e9067565f765821b03b1695443e77fd12d6ba74cb2676e81999712f50ef1c59` |
| Close fix | 432,480 | `2b802853f754b204fba3d83589579ce4d19adcaa90cb01fc5081c6ce07477420` |
| Larger loopback queue | 432,480 | `214e232fefa175ee331c08a8869a2f49453d4ab26070dd1ea8fbb08bfb76ae7b` |
| Larger TCP receive mailbox | 432,480 | `e3019e3cae67fa5bb10d63e4f2190ac4c34e5742f81ce0631e2535eef3b2fb56` |
