#pragma once

#include "../../control.hpp"

#include <array>
#include <cstdint>

namespace bench {
// The full sequence avoids guessing whether a small value wrapped or arrived late.
using Write = std::array<std::uint8_t, 5>;

[[nodiscard]] constexpr Write encode(control::Request input) {
    Write bytes{};
    for (unsigned i = 0; i < 4; ++i) {
        bytes[i] = static_cast<std::uint8_t>(input.sequence >> (8 * i));
    }
    bytes[4] = static_cast<std::uint8_t>(input.percent + 100);
    return bytes;
}

[[nodiscard]] constexpr control::Request decode(Write bytes) {
    std::uint32_t sequence{};
    for (unsigned i = 0; i < 4; ++i) {
        sequence |= static_cast<std::uint32_t>(bytes[i]) << (8 * i);
    }
    return {sequence, bytes[4] - 100};
}
// Status is independent of native packing.
enum Field : unsigned { value, led, disconnects, cutoffs, expiries, age_lo, age_hi, field_count };
using Status = std::array<std::uint8_t, field_count>;
inline constexpr int bad_sequence = 0x80;
inline constexpr int bad_percent = 0x81;
inline constexpr int stale = 0x82;
inline constexpr int busy = 0x83;

}  // namespace bench
