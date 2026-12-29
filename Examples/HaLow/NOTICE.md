# HaLow source patches

The two diffs below include lines from Morse Micro source files. Each patch has its own license, separate from the guide’s MIT license. The [build script](build.sh) applies them to a local copy of the [pinned upstream sources](README.md#rebuild-the-port). Upstream code, firmware and board data retain their respective terms.

## Access point guard

[ap-only.patch](ap-only.patch) · [GNU GPL version 3 or later](LICENSES/GPL-3.0-or-later.txt)

Copyright 2022–2025 Morse Micro. The [original driver file](https://github.com/MorseMicro/mm-iot-sdk/blob/4c1df889b25a95dc4fb4819cb38fb3d390f3f3d5/framework/morselib/src/umac/datapath/umac_datapath.c) carries the identifier `GPL-3.0-or-later OR LicenseRef-MorseMicroCommercial`. This patch uses the GPL option.

The December 2026 change checks that a local station interface and station object exist before comparing addresses in the AP receive path. The patch comes without warranty, as described in the linked GPL.

## Chip identification

[mm6108-check.patch](mm6108-check.patch) · [Apache License, Version 2.0](LICENSES/Apache-2.0.txt)

Copyright 2023 Morse Micro. The [original porting assistant file](https://github.com/MorseMicro/esp-halow/blob/18a81cfa971cfdb477b013cd0541ea70d2e05d32/halow/examples/porting_assistant/main/test_wlan_io.c) carries the identifier `Apache-2.0`.

The December 2026 change prints the detected chip family and ID and fails the diagnostic when the family differs from the expected MM6108.
