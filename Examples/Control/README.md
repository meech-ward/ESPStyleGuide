# Which command is current?

Run `./check.sh` on the host. [The model](Control.cpp) moves an imaginary dial between −100 and +100. A single owner handles one connection at a time. A successful result means **the owner accepted the requested value**. A transport acknowledgement, a change on an output and a measured change in a motor are separate observations.

The receiving adapter records a connection generation and a local monotonic timestamp *before* handing the command to the owner. The first sequence is positive and increases without wrapping in this short test. A delay of 20 ms in the local queue uses up 20 ms of the example's 250 ms lifetime. Rejected messages cannot renew an earlier command. A late disconnect from the old connection cannot affect a newer one. A fresh zero takes effect immediately.

The [controller](control.hpp) returns `std::expected<Command, Rejection>`. A successful command carries the local receipt time and percentage together. The host, WebSocket output task and BLE timer all call `Command::at(now)`. At 249 ms it returns the requested percentage. At 250 ms it returns zero. A disconnect clears the stored command. The host also exercises 1,000 consecutive [BLE encodings](Ble/main/wire.hpp) and rejects a late request after number 256.

The test checks desired state when queried. It has no clock task, transport, actuator or physical shutdown guarantee. The lifetime is a test value. A command delayed before receipt is indistinguishable from a fresh one here.

For a sensor watch use [the BLE subscriber](../AirBle/README.md) or [HTTP display](../AirDisplay/README.md). Both need the [same freshness rules](../AirStation/snapshot.hpp). The [connection tests](../Connections.md) show why new commands, current readings and acknowledged history each recover differently.

## Tests on the boards

The [WebSocket server](Wifi/README.md) and the [BLE pair](Ble/README.md) use the same [control model](control.hpp). Both drive the bare C6's active-low LED. Compare the GPIO pad after an incomplete WebSocket frame, an orderly BLE disconnect and a sudden restart of the BLE sender. Record command acknowledgement and expiry separately. A GPIO pad read cannot measure emitted light.

Before testing any physical output, identify the controller and motor, define the disabled state on boot, disconnect and reset, then verify it with the motor unpowered. Establish an independent stop mechanism. An expiring variable alone cannot stop hardware if its owner stalls.
