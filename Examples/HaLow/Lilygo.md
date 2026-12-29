# LILYGO T-Halow VER1 on the bench

**Both boards exchanged binary messages over HaLow using USB power and data cables.** Read the [ESP-IDF example](Uart/README.md) for setup and the [batch and outage tests](Uart/results/README.md) for the observed limits. The [RJ45 bridge](Bridge/README.md) also delivered 400 of 400 UDP replies and 5 MiB over TCP across two isolated Ethernet segments. The [interruption tests](Bridge/results/physical/README.md) show what recovered and what timed out.

The photographed PCB reads `T-Halow V1.0 24-08-23`. LILYGO [maps that exact marking to VER1](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/README.md#project). The board has an ESP32-S3-WROOM-1 and a separate TaiXin TX-AH radio marked `2AXPI-R900`, 902–928 MHz. Check both boards. LILYGO's [variant table](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/README.md#tx-ah-model-comparison) identifies `P9` and `NR` at opposite corners of the module as TX-AH-R900PNR. The [test report](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/docs/EMC%20Authentication/%E6%B3%B0%E8%8A%AFHalow%20FCC%20%E8%AE%A4%E8%AF%81/%E6%B3%B0%E8%8A%AFAH%E6%A8%A1%E5%9D%97FCC%E6%8A%A5%E5%91%8A-ES210106047W.pdf) covers several variants.

The two 16 MB S3s each run identical firmware. We left the display C6 on the third USB port alone. The [VER1 example](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/docs/ver1/network_mode/1_AP-STA.md) uses the S3 to forward serial commands. The TX-AH drives the Ethernet PHY and bridges traffic between two wired hosts. The [Seeed MM6108 builds](README.md) target different hardware.

For a wired application see the [isolated Ethernet measurements](Bridge/README.md#choose-what-has-to-arrive). UDP, TCP and mixed synthetic media crossed the paired radios while the S3s handled USB control. [Simultaneous serial messages](Bridge/Alongside/README.md) proved less dependable. **Keep the two RJ45 ports on separate network segments** to avoid a loop through the radio pair.

## What changed on the US bench

One original S3 console reported a continuous transmit test on startup. We stopped test mode on both and saw `test mode stoped` on each. We did not measure RF output. The [vendor test sketch](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/examples/Japan_MIC/Japan_MIC.ino) illustrates why rebooting an unfamiliar S3 can restart a radio test. The [`thalow` bench profile](../Bench/README.md) leaves the S3 in download mode on a probe.

We replaced the **S3 application only**. Both TX-AH modules reported `v1.6.4.3-28977, app:0`. We left their firmware intact, disabled LMAC and WNB debug output, selected 6 dBm and provisioned a dedicated WPA-PSK network. Both reported the existing `9080,9160,9240` list in tenths of a MHz and 2 MHz bandwidth. The country field was empty. These are observed settings on this pair, not a country selection procedure. The last run used automatic rate selection. Resetting the S3 leaves the TX-AH powered. Verify both roles again after a physical power cycle.

## Set up a pair

1. With power off, check the supplied antennas and local operating profile. Fit one matching antenna to each HaLow connector. A paired radio can reconnect at power-up. The [US module grant](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/docs/EMC%20Authentication/%E6%B3%B0%E8%8A%AFHalow%20FCC%20%E8%AE%A4%E8%AF%81/FCC%E8%AF%81%E4%B9%A6%200772-21_GRANT.pdf) calls for 20 cm antenna separation from people. Leave the camera, battery and card out.
2. Use two USB-C data cables. Identify each USB port and observe the existing firmware before writing anything. If the S3 forwards AT commands, send the [version and status queries](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/docs/AT_cmd.md) below one line at a time. Record firmware, mode, channel list, bandwidth, security mode and connection state per board. An explicit channel list overrides the frequency range. Keep keys and network identifiers out of logs.

   ```text
   AT+VERSION=?
   AT+MODE?
   AT+FREQ_RANGE?
   AT+CHAN_LIST?
   AT+BSS_BW?
   AT+KEYMGMT?
   AT+CONN_STATE
   ```

3. Use the [USB procedure](Uart/README.md#prepare-a-dedicated-pair) to assign the AP and station and run the application. A CONNECT light alone cannot establish delivery. LILYGO also documents [button pairing](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/docs/ver1/readme.md#how-to-pair). The runs here used commands instead.
4. For an IP test, connect each RJ45 socket to a different isolated Ethernet host. Use two cables, static addresses `192.0.2.1/24` and `192.0.2.2/24`, no gateway and no route to the home network. Run the [two Ethernet host roles](Bridge/README.md) using these addresses. Use the host probes for this path. The S3 UART messages are a separate transport. Keep firewalls enabled. Unplug one Ethernet cable to verify traffic stops, then reconnect and time the first correct reply. Repeat after cycling the AP. Record wired link, radio association and application recovery separately.

## Which UART pins work?

Both boards answered queries and exchanged binary data with **ESP RX GPIO4 and TX GPIO5 at 115200 8N1**. The [AT sketch](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/examples/AT_test/AT_test.ino) uses these assignments. The [factory header](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/examples/factory/utilities.h) reverses them. Check [schematic sheets 2–3](https://github.com/Xinyuan-LilyGO/T-Halow/blob/c6fe10811fc4ea4b67c18433f301b2f4baeac3dc/hardware/T-Halow%20V1.0%2024-08-23-Version1.pdf) and verify the module's transmit line with receive-only input before driving a pin.

## Can one replace a Seeed board?

This remains open. The linked AT guide lists WPA-PSK and NONE. Our [Seeed profile](Link/radio.c) requires SAE and protected management frames. Check the installed firmware for compatible network mode, security and channels before trying a mixed pair. Keep the Seeed security settings. [Earlier reports of failed association](https://github.com/Xinyuan-LilyGO/T-Halow/issues/7) are specific to other setups. Require a verified application reply from the intended peer.
