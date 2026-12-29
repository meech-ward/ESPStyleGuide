#pragma once

// BLE threshold characteristic, independent of native struct packing.
//
// Write: exactly 2 bytes, little-endian ppm. 0 = warning off, 400..5000 inclusive.
// Read: 15 bytes, little-endian.
//   0-1   threshold ppm in effect (0xFFFF when storage could not tell us)
//   2     origin: 0 default (no saved key), 1 saved, 2 unknown (storage error)
//   3-6   storage status that made it unknown (int32, else 0)
//   7     last change: 0 none, 1 saved, 2 rejected, 3 not saved, 4 uncertain
//   8-9   last requested ppm (saturated at 0xFFFF)
//   10-13 storage status of the last failed save (int32, else 0)
//   14    persistence still uncertain after any edit (0 or 1)

#include "room.hpp"

#include <array>
#include <cstdint>

namespace wire {

using Write = std::array<std::uint8_t, 2>;
using Read = std::array<std::uint8_t, 15>;

// ATT application error codes (0x80–0x9F) returned to the writer.
inline constexpr int out_of_range = 0x80;  // Nothing stored, nothing changed.
inline constexpr int not_saved = 0x81;     // This request stopped before the setter. Check byte 14.
inline constexpr int uncertain = 0x82;     // Read this characteristic to learn what applies.

[[nodiscard]] constexpr std::uint16_t decode(Write bytes) {
    return static_cast<std::uint16_t>(bytes[0] | (bytes[1] << 8));
}

[[nodiscard]] constexpr Write encode_write(std::uint16_t ppm) {
    return {static_cast<std::uint8_t>(ppm), static_cast<std::uint8_t>(ppm >> 8)};
}

// Zero means the write response is sent: validated, saved, committed and applied.
[[nodiscard]] constexpr int att_status(room::Outcome outcome) {
    switch (outcome) {
        case room::Outcome::saved: return 0;
        case room::Outcome::rejected: return out_of_range;
        case room::Outcome::not_saved: return not_saved;
        default: return uncertain;
    }
}

namespace detail {
constexpr void put16(Read& out, unsigned at, std::uint16_t value) {
    out[at] = static_cast<std::uint8_t>(value);
    out[at + 1] = static_cast<std::uint8_t>(value >> 8);
}
constexpr void put32(Read& out, unsigned at, room::Status value) {
    const auto bits = static_cast<std::uint32_t>(value);
    for (unsigned i = 0; i < 4; ++i) {
        out[at + i] = static_cast<std::uint8_t>(bits >> (8 * i));
    }
}
}  // namespace detail

[[nodiscard]] constexpr Read encode(const room::Threshold& threshold, const room::LastChange& change,
                                    bool persistence_uncertain) {
    Read out{};
    if (threshold) {
        detail::put16(out, 0, threshold->ppm);
        out[2] = threshold->origin == room::Origin::saved ? 1 : 0;
    } else {
        detail::put16(out, 0, 0xFFFF);
        out[2] = 2;
        detail::put32(out, 3, threshold.error());
    }
    out[7] = static_cast<std::uint8_t>(change.outcome);
    detail::put16(out, 8, change.requested);
    detail::put32(out, 10, change.error);
    out[14] = persistence_uncertain;
    return out;
}

}  // namespace wire
