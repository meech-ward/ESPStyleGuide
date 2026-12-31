# Sam’s ESP-IDF C++ Style Guide

Write modern C++ for ESP-IDF that’s easy to read, clear about failure and measured on real boards.

This is how I write C++ for ESP32 projects. I start with the code I want to call. Can I tell a missing setting from a failed read? What happens if Wi-Fi drops halfway through? How much flash and RAM does it use?

I want to hand this guide to another developer or a coding agent and get back C++ I’d be happy to have written myself.

Start with the [**ten-minute guide**](STYLE_GUIDE.md) for everyday C++. Add the [**ESP-IDF guide**](ESP_IDF.md) for builds, drivers, tasks and connections. Use the [**hardware handbook**](Hardware/README.md) when you’re choosing or wiring a board.

[Browse by question](Handbook.md) · [Run the examples](Examples/README.md) · [Use it with your agent](#use-it-with-your-agent) · [Run the checks](#run-the-checks)

## Take what you like

- The [handbook](Handbook.md) is organized around questions that come up while writing firmware. Start with one you’re dealing with today.
- [Examples](Examples/README.md) are yours to run and change. Most use a Seeed Studio XIAO board with an ESP32-C6 or ESP32-S3. Copy the [USB starter](Examples/Starter/README.md) into a new project, or [follow one sensor](Examples/Composition/GrowingAnApp.md) as it grows into an app with a display, BLE and HTTPS uploads.
- [Hardware](Hardware/README.md) covers the boards, sensors, displays, cameras and radios on my bench. [What to plug in](Examples/Hardware.md) starts with one board and a USB cable.
- [Research](Research/README.md) is where I measure my own advice. Reading a setting in C++ took [80 bytes more flash than C](Research/Performance.md#settings-at-startup) on an ESP32-C6. Formatting integers with `format_to_n` instead of `to_chars` added [over 350 KB](Research/Performance.md#the-larger-flash-cost).

## Try it without a board

The first lessons run on your computer. You need a [C++26 compiler and Python](#run-the-checks), but no ESP-IDF or hardware.

```sh
git clone https://github.com/meech-ward/ESPStyleGuide.git
cd ESPStyleGuide
./check.sh guide
```

This checks the guide and runs [three short C++ programs](Examples/Lessons/README.md). The first restores an LED’s brightness and shows why a saved zero, a missing setting and a failed read need different answers.

You can also [run Room Monitor on a laptop](Examples/RoomMonitor/README.md#run-the-preview). It uses a simulated CO₂ sensor and a real web page.

## Use it with your agent

Try one review before installing anything. Give your agent a copy of this repo and point it at [AGENTS.md](AGENTS.md).

```text
Read AGENTS.md in Sam’s ESP guide. Review one function in my project
and the code that calls it. Show me the ordinary call and what happens
when it fails. What would you change? What would you leave alone?
What would you need to measure on my board? Don’t edit files.
```

**Want the latest guide?** The optional [sam-esp skill](skills/sam-esp/SKILL.md) checks `main` once per task and keeps a copy for offline use. Pinning the skill doesn’t pin the guide.

**Want everyone on the same version?** Clone a [release](https://github.com/meech-ward/ESPStyleGuide/releases) and set `SAM_ESP_GUIDE` to its absolute path. The skill will read that copy and skip the network check. Without the skill, point your project instructions at that copy’s `AGENTS.md`.

<details>
<summary>Install sam-esp or pin a version</summary>

Run this from the root of your firmware project with a [GitHub CLI](https://cli.github.com/manual/gh_skill_install) that supports `gh skill`. For Claude Code, change `codex` to `claude-code`.

```sh
gh skill install meech-ward/ESPStyleGuide sam-esp --agent codex --scope project
```

Without `gh`, copy the whole [skill folder](skills/sam-esp) to `.agents/skills/sam-esp/` in your project, or to `.claude/skills/sam-esp/` for Claude Code. Make sure the destination doesn’t already exist.

To stay on version 1.0.0, clone that release next to your project. Start your agent from the same shell so it can see the variable.

```sh
git clone --depth 1 --branch v1.0.0 https://github.com/meech-ward/ESPStyleGuide.git ../ESPStyleGuide-1.0.0 &&
export SAM_ESP_GUIDE="$(cd ../ESPStyleGuide-1.0.0 && pwd -P)"
```

To pin the skill as well, add `--pin v1.0.0` to the install command. The [release notes](https://github.com/meech-ward/ESPStyleGuide/releases/tag/v1.0.0) describe that version.

The [helper](skills/sam-esp/scripts/guide.sh) needs Git, and network access for its first download. If an update fails, it warns you and uses the last complete copy. Your firmware doesn’t depend on the guide.

</details>

To use the installed skill on every firmware change, add a line to your existing project instructions, such as `AGENTS.md` or `CLAUDE.md`.

> Use sam-esp for ESP-IDF changes. Start with the ordinary call and what happens when it fails. This project’s explicit decisions take precedence.

## Where I use these ideas

- [Room Monitor](Examples/RoomMonitor/README.md) shows CO₂ readings in a browser and on a small round display, and stores them on a Raspberry Pi. You can change the warning limit from the web page or over BLE.
- [Offline storage](Examples/OfflineStorage/README.md) keeps readings in flash while Wi-Fi is down and uploads them when it’s back. Over [twelve hours and twelve disconnects](Examples/OfflineStorage/Endurance/README.md), all 9,112 readings ended up in the database with no duplicates.
- [Connected light](Examples/ConnectedLight/README.md) lets a WebSocket and a BLE controller share one LED. It decides who’s in control and what happens when one of them disconnects.

## Run the checks

Run these from the root of the repo. None of them need a board.

```sh
./check.sh guide   # links, the agent skill and the three lessons
./check.sh replay  # ESP32-S3 timings, recalculated from saved measurements
./check.sh host    # guide, plus host tests, simulations and device log replays
```

You need Bash, Git, Python 3.9+ and a C++ compiler that supports `-std=c++26` and `std::expected`. I use Apple Clang 21, and CI also runs the first two with GCC 14. Set `CXX` to choose a compiler. The `host` run takes several minutes and [needs a few more tools](CONTRIBUTING.md#host-checks).

To build firmware, [install ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/stable/esp32c6/get-started/index.html) and activate it in a new shell. Compare your version with the latest stable release, then build the USB starter for your board.

```sh
./check.sh latest
./check.sh starter c6     # XIAO ESP32-C6, 4 MB
./check.sh starter sense  # XIAO ESP32-S3 Sense, 8 MB
./check.sh starter plus   # XIAO ESP32-S3 Plus, 16 MB
```

With the tools for both chips installed, `./check.sh firmware` builds all three and the [BLE pair](Examples/Control/Ble/README.md).

None of these commands flash a board. Before you do, [check the board, flash size and port](Examples/Bench/README.md#know-which-board-will-change). The wireless examples are written for an isolated test network. Read the [security notes](Idf/Security.md) before using one with private data or real equipment.

## Contributing

Found code where a rule makes things worse? [Show me the call before and after](CONTRIBUTING.md), and the check that convinced you.

## When ESP-IDF changes

I use the latest stable ESP-IDF and the tools that come with it. The [reference builds](ESP_IDF.md#the-current-build) use ESP-IDF 6.1.1 and Espressif GCC 15.2.0. When a new release comes out, I [rebuild the examples and compare](CONTRIBUTING.md#on-an-sdk-upgrade) before changing the advice. Older measurements stay with the version that produced them.

[Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Separate licenses for two HaLow patches](Examples/HaLow/NOTICE.md) · [My Swift guide](https://github.com/meech-ward/SwiftStyleGuide)
