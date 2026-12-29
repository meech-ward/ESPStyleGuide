#pragma once

#include <array>
#include <cstdint>
#include <optional>

namespace wio {
using Bytes = std::array<std::uint8_t, 3>;

struct Step {
    const char* name;
    Bytes bytes;
    std::optional<std::uint8_t> expected_type{};

    [[nodiscard]] constexpr unsigned size() const {
        return expected_type ? 3 : 2;
    }
};

// Read status after a command we issued. The first GetStatus after reset
// returned 0x2a on both boards. Explicit RC standby gave 0x22.
// SetPacketType takes effect in RC standby. GetPacketType clocks out one
// status byte and one payload byte. Type zero is a meaningful observation.
inline constexpr std::array sequence{
    Step{"standby-rc", {0x80, 0}},
    Step{"standby-status", {0xc0, 0}},
    Step{"set-gfsk", {0x8a, 0}},
    Step{"check-gfsk", {0x11, 0, 0}, 0},
    Step{"set-lora", {0x8a, 1}},
    Step{"check-lora", {0x11, 0, 0}, 1},
};

enum class Verdict { ok, wrong_mode, command_error, wrong_type };

[[nodiscard]] constexpr Verdict check(const Step& step, Bytes reply) {
    if (step.bytes[0] != 0xc0 && !step.expected_type) {
        // Don't treat bytes clocked during a write as confirmation of that write.
        return Verdict::ok;
    }
    const auto mode = (reply[1] >> 4) & 7;
    const auto command = (reply[1] >> 1) & 7;
    if (mode != 2) {
        return Verdict::wrong_mode;
    }
    if (command == 3 || command == 4 || command == 5) {
        return Verdict::command_error;
    }
    if (step.expected_type && reply[2] != *step.expected_type) {
        return Verdict::wrong_type;
    }
    return Verdict::ok;
}
}  // namespace wio
