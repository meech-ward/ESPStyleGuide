# Improving the guide

[Guide home](README.md) · [How an example changes the guide](Examples/README.md#how-an-example-changes-the-guide)

Start with the smallest caller that makes you doubt a recommendation. Include the call before and after your change. If a disconnect, power loss or second reader changes the answer, show that part too. Tell us when you’d still choose the other approach.

## What belongs where?

- Keep the [ten-minute guide](STYLE_GUIDE.md) short. Put the decision, alternatives and failure examples in the [handbook](Handbook.md).
- Distinguish a language guarantee, an SDK contract, an observation on one board and a personal preference. Link the relevant SDK source or manufacturer documentation when a version or pin assignment matters.
- Put a standalone example in [Examples](Examples/README.md) and a comparison in [Research](Research/README.md). Give each example one obvious first check. Keep shared infrastructure proportional to the number of real callers.
- For [hardware](Hardware/README.md), name the host, flash size, carrier, revision and what else was connected. Include expected output, a likely wrong result and a way to tell them apart. Keep board identities, personal recordings, addresses and credentials out of the repository.

## Host checks

Run `./check.sh guide` for handbook edits. A marked excerpt must still occur in its source. See [how to mark excerpts](Handbook.md#use-and-update-the-guide). Run `SANITIZE=1 ./Examples/Lessons/check.sh` when changing those examples.

The broad `./check.sh host` run exercises C++26 mode, including `std::expected` chaining and `std::format_to_n`. Use a recent C and C++ toolchain, Bash, Git, Python 3.11+, Node.js with `node --test`, OpenSSL 3 development files and `shasum`. Some tests use loopback sockets. With FFmpeg available, the media checks also decode the synthetic clips. Each example lists its own additional build or interactive prerequisites. Use [the USB example](Examples/Starter/README.md) for a first device build.

For a firmware change, build the profiles it affects. State which checks ran on a host, against recorded data or on a physical board. If you claim a performance improvement, compare equivalent behavior and error paths with the same inputs, target, compiler, flags and memory configuration. Capture code size, RAM, stack or latency as appropriate. Preserve a failing case alongside the fix.

## On an SDK upgrade

The [upgrade review](.github/workflows/sdk-review.yml) compares the reference from [tools/sdk.py](tools/sdk.py) with [Espressif’s latest stable release](https://github.com/espressif/esp-idf/releases/latest) every Monday at 15:17 UTC. You can also run it from Actions. A mismatch fails that check and links here. The [firmware job](.github/workflows/firmware.yml) keeps building the reviewed SDK until a change lands.

1. Read the release notes and the [migration guides](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/migration-guides/index.html). On a branch, update `STABLE` in `tools/sdk.py` and the corresponding `IDF_SHA256` in the workflow. The job verifies the full Espressif release ZIP with submodules. Use the digest of the asset named `esp-idf-<tag>.zip`. The GitHub source archive has different contents.
2. Activate that SDK with its paired tools in a fresh shell. Start from a clean checkout. Run `./check.sh latest`, `./check.sh guide`, `./check.sh host` and `./check.sh firmware`. The firmware job compiles the copied USB example for all three boards and both sides of the BLE exercise. It checks chip, capacity and image identity without touching a device.
3. Build both component consumers with `./check.sh esp32c6` and `./check.sh esp32s3`. Try [the module importer](Research/Language.md#modules), [the Xtensa return-value case](Examples/LoRa/README.md#why-fill-the-result-directly) and any driver affected by the release. Review changes to language modes, dependencies, code size and memory before changing a recommendation.
4. Update [the build reference](ESP_IDF.md#the-current-build) and [changelog](CHANGELOG.md). Name any workarounds you removed and any tests still waiting on hardware. Keep old measurements with the SDK that produced them. Repeat the physical tests before claiming a new timing, power or recovery result.
5. After merging, rerun the upgrade review. The guide’s release number changes independently of ESP-IDF.

To inspect the release asset from the command line, compare the published digest with the download you plan to use.

```sh
gh api repos/espressif/esp-idf/releases/latest --jq '.assets[] | [.name, .digest] | @tsv'
```
