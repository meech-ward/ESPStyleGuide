# A two-client Wi-Fi link on the C6

When a board can see the usual access point but cannot join, try the same application at short range. This bare XIAO C6 runs a WPA2 access point on channel 1 and serves local DHCP. One station is the Sense. The other is the receiver's spare Wi-Fi interface. The C6 has no upstream connection. Keep the receiver's management connection on Ethernet, with the temporary Wi-Fi profile excluded from default routing.

## Reproduce

1. Build `./check.sh link` with the active ESP-IDF environment. Identify the C6 and flash `Examples/LocalLink/.build/esp32c6` using the [bench runner](../Bench/README.md).
2. Use the runner's `join` command with a unique test SSID and private temporary passphrase on stdin. In this firmware the command **starts** the access point. The first IP belongs to the C6. The console reports the client count and RSSI every three seconds.
3. Join the receiver to that SSID. Confirm its local route. Use a dedicated interface and avoid subnet overlap. Provision [SenseStream](../SenseStream/README.md) with the same test settings and use the Sense's assigned IP for its client. The two wireless hops share air time.
4. When testing finishes, remove the temporary receiver profile, discard the temporary passphrase and reset or repurpose the C6. The AP credentials are RAM-only.

## Association trials on 14 December 2026

The test used ESP-IDF 6.1.1, GCC 15.2.0, GNU C++26 and C23, `-Os`, no RTTI or exceptions. C6 firmware ELF SHA-256 `7e66c89df915e3f10b5157f6ae166d07b9437ce5521543761bb13ed5af562f7c`. The Sense ran [the wireless media test](../SenseStream/README.md) with the 8 MB S3 profile. The Raspberry Pi receiver stayed connected to the C6 on its spare interface. Its usual IoT AP remained on channel 11.

[Three reset trials](results.txt) all saw the C6 at −65 to −63 dBm. The Sense got no lease during the 16-second host deadline, with authentication timeout events (reason 2). The first check is only a scan. It says nothing about whether packets in the reverse direction arrived. See Espressif's [station connection sequence](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/wifi-driver/station-scenarios.html).

In each trial, a USB `LOWPOWER` command set the maximum transmit-power parameter to 34 quarter-dBm units on the Sense. The station then joined. A subsequent `DROP` and rejoin also succeeded in all three trials. This is a useful diagnostic for this assembly. The cap always came second. We did not measure RF output or supply voltage. The result cannot establish why association initially failed, or explain earlier USB enumeration problems on another host. Keep the SDK default for new projects.

The C6 and Plus joined the Pi's normal access point directly. The Sense failed to join it in this setup, including a lower-power attempt. Its successful [wireless trials](../SenseStream/results/README.md) used the C6 access point. Check the external antenna and repeat direct association in the next physical session. The Pi ended on its original channel 11 and the temporary client profile was removed.

A later build against the current shared USB diagnostics linked at 836,416 bytes with ELF SHA-256 `a514d71d9ceaf561d0623f22d914aa60e7c934beb72dbc72d3349f04dbb16de5`. The association trials above used the earlier image.
