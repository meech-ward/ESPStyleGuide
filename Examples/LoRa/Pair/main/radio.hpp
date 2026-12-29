#pragma once

#include "bus.hpp"
#include <protocol.hpp>

#include <cstdint>
#include <expected>
#include <optional>

namespace pairlab {
inline constexpr std::uint32_t frequency_hz = 907'800'000;
inline constexpr int power_dbm = -9;

struct Reception {
    Packet packet;
    int rssi_dbm;
    int snr_db;
};

template <class T>
using Result = std::expected<T, const char*>;

[[nodiscard]] Result<void> configure(wio::Bus& bus);
[[nodiscard]] Result<void> transmit(wio::Bus& bus, Packet packet);
// A normal RX timeout, CRC error or unrelated payload yields no packet.
// A transport error ends this boot's experiment.
[[nodiscard]] Result<std::optional<Reception>> receive(wio::Bus& bus, unsigned timeout_ms);
}  // namespace pairlab
