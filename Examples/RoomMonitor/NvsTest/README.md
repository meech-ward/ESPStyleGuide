# Interrupted settings writes

**The same error restored two different values.** A monitor operating at 1,200 ppm tried to save 900. With a write budget of eight four-byte words, the next process restored 1,200. With nine, it restored 900. Both setters reported `ESP_ERR_FLASH_OP_FAIL`. This is why the [service](../main/service.hpp) keeps the live warning, marks the stored value uncertain and advances the revision. An operator can issue a new edit against that revision.

Run from the workspace root with the matched ESP-IDF environment.

```sh
# Activate your ESP-IDF environment first.
./Examples/RoomMonitor/NvsTest/check.sh
```

The [script](check.sh) builds ESP-IDF 6.1.1's Linux target using the [Reconcile lab](../../../Research/Storage.md#nvs-recovery) configuration and the monitor's [partition table](../partitions.csv). It compares the staged [settings.cpp](../main/settings.cpp) and headers byte for byte with the app. The [probe](probe.cpp) calls the real SDK without wrapping NVS. The [runner](run.py) checks status, outcome and restored value against the earlier lab's recordings and adds the monitor's explicit zero limit.

Each trial starts from a seeded image. Two high readings raise the warning. The emulator limits partition writes for the edit, then the probe checks a stale revision and an invalid limit without further writes. A separate process opens the same bytes after exit, with no intervening NVS shutdown or commit. The shared `nvs` handle still reads 1,777 using the same namespace and key, and its full 24 KiB remain byte-identical. This tests serialized SDK recovery. Physical power loss, timing and concurrent flash traffic remain unmeasured.

## [Recorded results](results.txt)

| Words allowed for 900 | Status | Live ppm | After reboot |
| --- | --- | ---: | ---: |
| 0–8 | Flash operation failed | 1,200 | 1,200 |
| 9 | Flash operation failed | 1,200 | 900 |
| 10 | Previous entry removal failed | 1,200 | 900 |
| 11 | Saved | 900 | 900 |

- Across the same 12 budgets, all 48 explicit follow-ups saved and restored their requested values of 0, 900, 1,200 or 1,400.
- A second budget of 0–20 words covered remount and a new request for 1,400 after each of the 11 uncertain first edits. Of 231 trials, 90 failed before the setter, 112 were uncertain and 29 succeeded. **22 uncertain second edits restored 1,400.** Repeating those 231 trials with an explicit unrestricted third edit restored 1,200 every time.
- Two additional startups found a string or an out-of-range integer under `limit`. Both withheld the limit until an explicit repair. Both restored 888 after reboot.

Detailed rows go to `work/room-build/nvs/trials.txt`. A budget or follow-up of −1 means the step was omitted. The live fields describe the last limited edit, before any unrestricted follow-up.
