# Sam’s ESP-IDF C++ Style Guide

Wi-Fi is back after a ten-minute outage. Which sensor reading should the board send first?

On my workbench the screen needed the newest reading. The recorder needed the oldest one it hadn’t saved yet. Over [twelve hours on an ESP32-C6](Examples/OfflineStorage/Endurance/README.md), the screen showed 8,855 distinct readings and the database stored all 9,112. Both did their jobs.

This is how I write modern C++ for ESP-IDF. I start with the code I want to call, make failure visible and measure what it costs on the board. I want another developer or agent to be able to pick up a project and make decisions I’d recognize as my own.

**[Read the ten-minute guide](STYLE_GUIDE.md)** · [Browse by question](Handbook.md) · [Choose a board](Hardware/README.md) · [Find an example](Examples/README.md) · [Use the agent skill](#use-it-with-your-agent)

## Try one decision

An LED is already on. Restore its saved brightness. What should happen if the saved value is zero, if the key is missing, or if the read fails?

[Compare two C++ callers](Examples/Lessons/LocalFailure.cpp), then [run the three lessons](Examples/Lessons/README.md). The last one uses the same history code as the sensor firmware. No ESP-IDF installation or board needed.

```sh
git clone https://github.com/meech-ward/ESPStyleGuide.git
cd ESPStyleGuide
./check.sh guide
```

| What are you working on? | Where I’d start |
| --- | --- |
| Choosing between a value, an optional, an error and an SDK status | [Read the call site](Cpp/Results.md) and [try a failed save](Examples/Lessons/Save.cpp). |
| Adding ESP-IDF to a small C++ feature | [Choose the boundary](ESP_IDF.md) and [build one USB console](Examples/Starter/README.md). |
| Getting a board to respond | [Identify the XIAO and its carrier](Hardware/README.md), then [look for pin conflicts](Examples/Hardware.md). |
| Handling a reconnect | Try [BLE](Examples/Control/Ble/README.md) or [WebSocket](Examples/SocketClient/README.md) separately, then [share an output](Examples/ConnectedLight/README.md). |
| Adding a camera, microphone or long-range radio | [Check the Sense assembly](Hardware/Sense.md), [bound the preview queue](Examples/Preview/README.md) and compare [HaLow](Hardware/HaLow.md) with [LoRa](Hardware/LoRa.md). |
| Combining several services | [Grow one sensor into an application](Examples/Composition/GrowingAnApp.md), then [try Room Monitor on a laptop](Examples/RoomMonitor/README.md#run-the-preview). |
| Deciding whether an abstraction is worth it | [Read the measurements](Research/README.md) and [replay the S3 comparison](Research/Performance.md#timed-on-s3). |

## Use it with your agent

Try a review before installing anything. Give the agent this repository and a function from your project.

> Read AGENTS.md in Sam’s ESP guide. Review this function and one caller. Show the ordinary call and what happens when it fails. What would you change, what would you leave alone, and what would you need to measure on my board? Don’t edit files.

For ongoing work, install [sam-esp](skills/sam-esp/SKILL.md) from **your firmware project** with a GitHub CLI that supports `gh skill`.

```sh
gh skill install meech-ward/ESPStyleGuide sam-esp --agent codex --scope project
```

For Claude Code, use `--agent claude-code`. You can also copy the whole [skill directory](skills/sam-esp) into an unused `.agents/skills/sam-esp/` or `.claude/skills/sam-esp/` in your project. Ask your agent to **use sam-esp** and name the guide revision it read.

The [helper](skills/sam-esp/scripts/guide.sh) checks `main` once per task and keeps a local copy for offline use. The first download needs Git and network access. Pinning the skill leaves the guide free to update. For a fixed version, set `SAM_ESP_GUIDE` to the absolute path of a checkout at the chosen commit, or point project instructions directly at that copy’s [AGENTS.md](AGENTS.md). Your firmware doesn’t depend on the guide.

### Keep a project on 1.0.0

For a team or a reproducible comparison, point the skill at the same guide for each task. Start the agent from the shell where you set the variable. The destination below must be new.

```sh
git clone --depth 1 --branch v1.0.0 https://github.com/meech-ward/ESPStyleGuide.git ../ESPStyleGuide-1.0.0 &&
export SAM_ESP_GUIDE="$(cd ../ESPStyleGuide-1.0.0 && pwd -P)"
```

To pin the skill as well, include `--pin v1.0.0` in the installation command. The [release notes](https://github.com/meech-ward/ESPStyleGuide/releases/tag/v1.0.0) describe this edition.

## Run the checks

From the repository root, use Bash, Git, Python 3.9+ and a host C++ compiler with `-std=c++26` and `std::expected`. Set `CXX` if needed. The reference host uses Apple Clang 21. The checks below use no physical devices.

| Command | What it checks |
| --- | --- |
| `./check.sh guide` | Local links, heading anchors, source excerpts, the agent skill’s cache, the standalone starter copy and three compiled lessons. |
| `./check.sh replay` | Three optimization profiles from the S3 Plus, using saved measurements. |
| `./check.sh host` | The guide plus portable tests, simulations, local sockets and device log replays. Allow several minutes. See [host prerequisites](CONTRIBUTING.md#host-checks). |

For firmware, [install and activate ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/get-started/index.html) in a fresh shell with its matching tools. Run `idf.py --version` and `./check.sh latest` to compare with the latest stable release online. The [reference runs](ESP_IDF.md#the-current-build) used ESP-IDF 6.1.1 and Espressif GCC 15.2.0. Keep measurements tied to their original SDK and hardware.

```sh
./check.sh starter c6     # XIAO ESP32-C6, 4 MB
./check.sh starter sense  # XIAO ESP32-S3 Sense, 8 MB
./check.sh starter plus   # XIAO ESP32-S3 Plus, 16 MB
```

With both toolchains installed, `./check.sh firmware` repeats the README copy in a temporary directory and builds all three USB variants there. It also builds the [BLE peripheral and central](Examples/Control/Ble/README.md) in the checkout. The [firmware workflow](.github/workflows/firmware.yml) checks language flags, both flash headers and the linked ELF for each image. The [weekly SDK check](.github/workflows/sdk-review.yml) flags a new stable release for [review](CONTRIBUTING.md#on-an-sdk-upgrade).

These commands build only. Before writing a device, [match the physical board, flash size and port](Examples/Bench/README.md#know-which-board-will-change). Examples assume an isolated bench. Keep credentials and real recordings private. Read the [device security guidance](Idf/Security.md) before using a demonstration protocol with private data or a real actuator.

## Help improve the guide

[Show me a caller where a rule breaks down](CONTRIBUTING.md). I’d like to see the smallest change that makes it clearer, safer or cheaper, and the check that convinced you.

[What changed](CHANGELOG.md) · [MIT license](LICENSE) · [Separate licenses for two HaLow patches](Examples/HaLow/NOTICE.md) · [My Swift guide](https://github.com/meech-ward/SwiftStyleGuide)
