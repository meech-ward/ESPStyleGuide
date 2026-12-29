#pragma once

#include <array>
#include <charconv>
#include <cstdint>
#include <optional>
#include <string_view>
#include <system_error>

namespace receipt {
enum class Side { tx, rx };
enum class Mode { seed, resume, cut, inspect };

struct Command {
    Side side;
    Mode mode;
    std::uint32_t run;
    std::array<std::uint32_t, 8> values;
};

[[nodiscard]] constexpr std::optional<Command> parse(std::string_view line) {
    Command command{};
    if (line.starts_with("TX ")) {
        command.side = Side::tx;
    } else if (line.starts_with("RX ")) {
        command.side = Side::rx;
    } else {
        return std::nullopt;
    }
    line.remove_prefix(3);

    const auto space = line.find(' ');
    if (space == line.npos) {
        return std::nullopt;
    }
    const auto mode = line.substr(0, space);
    if (mode == "SEED") {
        command.mode = Mode::seed;
    } else if (mode == "RESUME") {
        command.mode = Mode::resume;
    } else if (mode == "CUT") {
        command.mode = Mode::cut;
    } else if (mode == "INSPECT") {
        command.mode = Mode::inspect;
    } else {
        return std::nullopt;
    }
    line.remove_prefix(space + 1);

    const bool samples = command.side == Side::tx &&
                         (command.mode == Mode::seed || command.mode == Mode::cut);
    if (line.size() != 8 + (samples ? 1 + command.values.size() : 0)) {
        return std::nullopt;
    }
    const auto run = line.substr(0, 8);
    const auto end = run.data() + run.size();
    const auto parsed = std::from_chars(run.data(), end, command.run, 16);
    if (parsed.ec != std::errc{} || parsed.ptr != end || !command.run ||
        run.find_first_of("ABCDEF") != run.npos) {
        return std::nullopt;
    }
    if (!samples) {
        return command;
    }
    if (line[8] != ' ') {
        return std::nullopt;
    }
    line.remove_prefix(9);
    for (auto& value : command.values) {
        if (line.front() != '0' && line.front() != '1') {
            return std::nullopt;
        }
        value = line.front() - '0';
        line.remove_prefix(1);
    }
    return command;
}
}  // namespace receipt
