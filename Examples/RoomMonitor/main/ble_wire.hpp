#pragma once

#include "model.hpp"

#include <host/ble_hs.h>

#include <array>
#include <cstdint>

namespace room::ble {

inline constexpr char name[] = "RoomAir";
// UUIDs in NimBLE byte order. Flags, UUID and name occupy 30 of 31 bytes.
inline constexpr ble_uuid128_t service_id = BLE_UUID128_INIT(
    0x3e, 0x9b, 0x03, 0x67, 0x87, 0x81, 0xfb, 0xa8,
    0x54, 0x4f, 0x7a, 0x1c, 0x00, 0x53, 0x23, 0x84);
inline constexpr ble_uuid128_t setting_id = BLE_UUID128_INIT(
    0x3e, 0x9b, 0x03, 0x67, 0x87, 0x81, 0xfb, 0xa8,
    0x54, 0x4f, 0x7a, 0x1c, 0x01, 0x53, 0x23, 0x84);

// One read and one acknowledged write each fit the minimum ATT MTU of 23.
using Status = std::array<std::uint8_t, 20>;
using Edit = std::array<std::uint8_t, 14>;
static_assert(Status{}.size() <= 22 && Edit{}.size() <= 20);

struct Version {
    std::uint64_t boot;
    std::uint32_t revision;
};

constexpr void put(auto& bytes, unsigned at, auto n) {
    for (unsigned i = 0; i < sizeof(n); ++i) {
        bytes[at + i] = static_cast<std::uint8_t>(n >> (8 * i));
    }
}

template<class T>
constexpr T get(const auto& bytes, unsigned at) {
    T n{};
    for (unsigned i = 0; i < sizeof(T); ++i) {
        n |= static_cast<T>(bytes[at + i]) << (8 * i);
    }
    return n;
}

[[nodiscard]] constexpr Version version(const auto& bytes) {
    return {get<std::uint64_t>(bytes, 0), get<std::uint32_t>(bytes, 8)};
}

[[nodiscard]] constexpr Edit edit(Version observed, std::uint16_t ppm) {
    Edit bytes{};
    put(bytes, 0, observed.boot);
    put(bytes, 8, observed.revision);
    put(bytes, 12, ppm);
    return bytes;
}

[[nodiscard]] inline int write(auto& service, const auto* packet) {
    Edit bytes{};
    if (!packet || OS_MBUF_PKTLEN(packet) != bytes.size() ||
        os_mbuf_copydata(packet, 0, bytes.size(), bytes.data()) != 0) {
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }
    const auto [boot, revision] = version(bytes);
    switch (service.edit(boot, revision, get<std::uint16_t>(bytes, 12))) {
        case Outcome::saved: return 0;
        case Outcome::rejected: return 0x80;
        case Outcome::conflict: return 0x81;
        case Outcome::busy: return 0x82;
        case Outcome::failed: return 0x83;
        case Outcome::uncertain: return 0x84;
        case Outcome::none: break;
    }
    return 0x0e; // Unlikely error. Never translate an unexpected result to success.
}

constexpr std::uint16_t unknown_limit = 0xffff;
constexpr unsigned reading = 1, fault = 2, uncertain = 4, fallback = 8, storage_fault = 16;

// Freeze these codes independently of enum declaration order.
constexpr std::array outcomes{Outcome::none, Outcome::saved, Outcome::rejected,
    Outcome::conflict, Outcome::busy, Outcome::failed, Outcome::uncertain};
constexpr std::array warnings{Warning::unavailable, Warning::disabled, Warning::normal,
    Warning::pending, Warning::active, Warning::awaiting, Warning::stale};

constexpr std::uint8_t code(const auto& values, auto value) {
    for (unsigned i = 0; i < values.size(); ++i) {
        if (values[i] == value) {
            return static_cast<std::uint8_t>(i);
        }
    }
    return 0xff;
}

[[nodiscard]] inline Status status(const Snapshot& state, std::uint64_t now) {
    Status bytes{};
    put(bytes, 0, state.boot);
    put(bytes, 8, state.revision);
    put(bytes, 12, state.limit.value_or(unknown_limit));
    if (state.reading) {
        put(bytes, 14, std::uint16_t{state.reading->ppm});
    }
    bytes[16] = (state.reading ? reading : 0) | (state.sensor_error ? fault : 0)
              | (state.uncertain ? uncertain : 0) | (state.from_default ? fallback : 0)
              | (state.storage_error ? storage_fault : 0);
    bytes[17] = code(warnings, state.warning(now));
    bytes[18] = code(outcomes, state.latest);
    bytes[19] = 1;
    return bytes;
}

}  // namespace room::ble
