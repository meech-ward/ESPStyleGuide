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

Run `./check.sh latest` with the new SDK active. Start in clean build directories. Revisit [the language probes](Research/Language.md), target flags and relevant drivers. Retest workarounds before retaining them. A fresh build establishes compatibility. Repeat the physical test before changing its measured results.
