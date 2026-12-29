#pragma once

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <optional>
#include <span>

namespace offline {

enum class Error { full, stale, io, corrupt, invalid, unavailable };
using Status = std::expected<void, Error>;

struct Id {
    std::uint64_t boot;
    std::uint32_t sequence;
    bool operator==(const Id&) const = default;
};

struct Sample {
    std::uint64_t boot, time_ms, destination;
    std::uint32_t sequence;
    std::int32_t temp_mc;
    std::uint32_t rh_milli;
    std::uint16_t ppm;

    [[nodiscard]] constexpr Id id() const { return {boot, sequence}; }
    bool operator==(const Sample&) const = default;
};

using Next = std::expected<std::optional<Sample>, Error>;
using Block = std::array<std::byte, 48>;

struct Metrics {
    std::uint64_t programmed_bytes{}, erases{};
};

[[nodiscard]] constexpr bool valid(const Sample& r) {
    return r.boot && r.sequence && r.destination && r.time_ms <= INT64_MAX &&
           r.temp_mc >= -45'000 && r.temp_mc <= 130'000 && r.rh_milli <= 100'000;
}

namespace wire {
constexpr void put(Block& data, unsigned offset, std::uint64_t value, unsigned bytes) {
    for (unsigned i = 0; i < bytes; ++i) {
        data[offset + i] = static_cast<std::byte>(value & 0xff);
        value >>= 8;
    }
}

constexpr std::uint64_t get(const Block& data, unsigned offset, unsigned bytes) {
    std::uint64_t value{};
    for (unsigned i = 0; i < bytes; ++i) {
        value |= std::uint64_t(data[offset + i]) << (8 * i);
    }
    return value;
}

constexpr std::uint32_t checksum(const Block& data) {
    std::uint32_t sum = UINT32_MAX;
    for (const auto b : std::span{data}.first<44>()) {
        sum ^= std::uint32_t(b);
        for (unsigned bit = 0; bit < 8; ++bit) {
            sum = (sum >> 1) ^ ((sum & 1u) ? 0xedb88320u : 0u);
        }
    }
    return ~sum;
}
}  // namespace wire

// Stable bytes across compilers. No reliance on object padding or host byte order.
[[nodiscard]] constexpr Block encode(const Sample& r) {
    Block data{};
    wire::put(data, 0, 0x01534d52, 4);  // RMS, version 1
    wire::put(data, 4, r.boot, 8);
    wire::put(data, 12, r.time_ms, 8);
    wire::put(data, 20, r.destination, 8);
    wire::put(data, 28, r.sequence, 4);
    wire::put(data, 32, std::bit_cast<std::uint32_t>(r.temp_mc), 4);
    wire::put(data, 36, r.rh_milli, 4);
    wire::put(data, 40, r.ppm, 2);
    wire::put(data, 44, wire::checksum(data), 4);
    return data;
}

[[nodiscard]] constexpr std::expected<Sample, Error> decode(const Block& data) {
    if (wire::get(data, 0, 4) != 0x01534d52 || wire::get(data, 42, 2) ||
        wire::get(data, 44, 4) != wire::checksum(data)) {
        return std::unexpected(Error::corrupt);
    }
    Sample r{wire::get(data, 4, 8), wire::get(data, 12, 8), wire::get(data, 20, 8),
             std::uint32_t(wire::get(data, 28, 4)),
             std::bit_cast<std::int32_t>(std::uint32_t(wire::get(data, 32, 4))),
             std::uint32_t(wire::get(data, 36, 4)), std::uint16_t(wire::get(data, 40, 2))};
    if (!valid(r)) {
        return std::unexpected(Error::corrupt);
    }
    return r;
}

}  // namespace offline
