#pragma once

#include "../../AirStation/snapshot.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace bench {

// One notification, including at the default ATT MTU. Little endian. This
// service uses a 32-bit boot nonce. An empty reading has a zeroed prefix.
inline constexpr std::size_t packet_size = 20;
using Packet = std::array<std::uint8_t, packet_size>;

[[nodiscard]] constexpr Packet encode(const air::Report& report) {
    Packet bytes{};
    auto write = [&bytes](unsigned offset, unsigned size, unsigned value) {
        for (unsigned i = 0; i < size; ++i) {
            bytes[offset + i] = static_cast<std::uint8_t>(value >> (8 * i));
        }
    };
    if (report.sample) {
        const auto& s = *report.sample;
        if (!s.boot || s.boot > UINT32_MAX || !s.sequence || s.ppm > UINT16_MAX ||
            s.temp_mc < -45'000 || s.temp_mc > 130'000 || s.rh_milli > 100'000) {
            // A nonzero boot with sequence zero is an invalid frame, distinct
            // from an empty sensor. Never silently narrow a larger identity.
            bytes[0] = 1;
            return bytes;
        }
        write(0, 4, static_cast<unsigned>(s.boot));
        write(4, 4, s.sequence);
        write(8, 2, s.ppm);
        write(10, 3, static_cast<unsigned>(s.temp_mc + 45'000));
        write(13, 3, s.rh_milli);
        // Saturation keeps an old value stale after 65.535 seconds.
        write(16, 2, std::min<std::uint64_t>(report.age_ms, UINT16_MAX));
    }
    // The sensor owner returns ESP_OK, ESP_FAIL or a positive driver code.
    write(18, 2, report.error >= 0 && report.error < UINT16_MAX ? report.error : UINT16_MAX);
    return bytes;
}

[[nodiscard]] constexpr std::expected<air::Report, air::State>
decode(std::span<const std::uint8_t> bytes) {
    if (bytes.size() != packet_size) {
        return std::unexpected(air::State::invalid);
    }
    auto read = [bytes](unsigned offset, unsigned size) {
        unsigned value{};
        for (unsigned i = 0; i < size; ++i) {
            value |= static_cast<unsigned>(bytes[offset + i]) << (8 * i);
        }
        return value;
    };
    const auto code = read(18, 2);
    air::Report report{{}, read(16, 2), code == UINT16_MAX ? -1 : static_cast<int>(code)};
    if (read(4, 4) == 0) {
        for (auto byte : bytes.first(18)) {
            if (byte != 0) {
                return std::unexpected(air::State::invalid);
            }
        }
        return report;
    }
    const air::Sample sample{read(0, 4), read(4, 4), read(8, 2),
                             static_cast<int>(read(10, 3)) - 45'000, read(13, 3)};
    if (!sample.boot || sample.temp_mc > 130'000 || sample.rh_milli > 100'000) {
        return std::unexpected(air::State::invalid);
    }
    report.sample = sample;
    return report;
}

}  // namespace bench
