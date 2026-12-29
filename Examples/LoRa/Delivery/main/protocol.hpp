#pragma once

#include <delivery.hpp>

#include <cstdint>
#include <initializer_list>
#include <optional>
#include <span>

namespace pairlab {
using Frame = delivery::Packet;

struct Packet {
    delivery::Kind kind;
    delivery::Reading reading;
};

[[nodiscard]] inline Frame encode(Packet packet) {
    return delivery::pack(packet.kind, packet.reading);
}

// The shared format checks the marker, run, ID and CRC. This experiment
// accepts just one batch of eight binary readings in either direction.
[[nodiscard]] inline std::optional<Packet> decode(std::span<const std::uint8_t> bytes) {
    for (const auto kind : {delivery::Kind::data, delivery::Kind::ack}) {
        const auto reading = delivery::unpack(kind, bytes);
        if (reading && reading->id <= 8 && reading->value <= 1) {
            return Packet{kind, *reading};
        }
    }
    return std::nullopt;
}
}  // namespace pairlab
