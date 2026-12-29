#pragma once

#include <cstdint>
#include <optional>

namespace room {

enum class Outcome { none, saved, rejected, conflict, busy, failed, uncertain };
enum class Warning { unavailable, disabled, normal, pending, active, awaiting, stale };

[[nodiscard]] constexpr const char* label(Outcome result) {
    switch (result) {
        case Outcome::none: return "none";
        case Outcome::saved: return "saved";
        case Outcome::rejected: return "rejected";
        case Outcome::conflict: return "conflict";
        case Outcome::busy: return "busy";
        case Outcome::failed: return "failed";
        case Outcome::uncertain: return "uncertain";
    }
    return "failed";
}

[[nodiscard]] constexpr const char* label(Warning warning) {
    switch (warning) {
        case Warning::unavailable: return "unavailable";
        case Warning::disabled: return "disabled";
        case Warning::normal: return "normal";
        case Warning::pending: return "pending";
        case Warning::active: return "active";
        case Warning::awaiting: return "awaiting";
        case Warning::stale: return "stale";
    }
    return "unavailable";
}

[[nodiscard]] constexpr bool valid_limit(std::uint16_t ppm) {
    return ppm == 0 || (ppm >= 400 && ppm <= 5000);
}

struct Reading {
    std::uint32_t sequence;
    std::uint64_t time_ms;
    std::uint16_t ppm;
    int temp_mc;
    unsigned rh_milli;

    [[nodiscard]] constexpr std::uint64_t age(std::uint64_t now) const {
        return now >= time_ms ? now - time_ms : 0;
    }

    [[nodiscard]] constexpr bool stale(std::uint64_t now) const {
        return age(now) >= 12'000;
    }
};

// A conversion advances sequence. Only an edit that could have changed
// storage advances revision. Both are scoped to the producer's boot.
struct Snapshot {
    std::uint64_t boot{};
    std::uint32_t revision{1};
    std::optional<std::uint16_t> limit{};
    std::optional<Reading> reading{};
    std::uint8_t streak{};
    int sensor_error{};
    int storage_error{};
    bool uncertain{};
    Outcome latest{Outcome::none};
    bool from_default{};
    bool awaiting_sample{};

    [[nodiscard]] constexpr Warning warning(std::uint64_t now) const {
        if (!reading || sensor_error) {
            return Warning::unavailable;
        }
        if (reading->stale(now)) {
            return Warning::stale;
        }
        if (!limit) {
            return Warning::unavailable;
        }
        if (*limit == 0) {
            return Warning::disabled;
        }
        if (awaiting_sample) {
            return Warning::awaiting;
        }
        if (streak == 0) {
            return Warning::normal;
        }
        return streak == 1 ? Warning::pending : Warning::active;
    }
};

}  // namespace room
