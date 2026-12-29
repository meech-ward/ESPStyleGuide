# When can the station report an address?

Run `./Examples/components/bench_wifi/check.sh` from the workspace root. Set `SANITIZE=1` to add ASan and UBSan.

The [host test](check.cpp) compiles [the station](../bench_wifi.cpp) with the offline trial enabled. It records the callbacks installed by station startup and runs the station task with a virtual USB clock. A new association permits the next IPv4 lease to set `online`. Disconnect clears that permission. Otherwise, a late lease can cancel a pending retry when the station task next looks at `online`.

The test delivers leases before association, immediately after disconnect, while the reconnect timer runs and after a connection request succeeds but before the new association. It checks a normal join and renewal, registration failure, the one-second `DROP` and ten-minute `HOLD`, a synchronous connect error and a failed association reported later.

This component has one station. Only the default event loop callback touches the association flag. The test simulates event order and elapsed time. It cannot establish how often that order occurs on a board, detect a missing callback or distinguish a lease from a previous connection once a new association has arrived. Confirm peer readiness with an application response.
