#pragma once

#include <chrono>
#include <expected>

namespace sampling {
using Instant = std::chrono::time_point<std::chrono::steady_clock, std::chrono::microseconds>;

enum class Miss { too_short, still_early, sleep_failed, too_late };

// One owner, one boot, at most two sleep requests. The caller skips a missed slot.
[[nodiscard]] constexpr std::expected<void, Miss> wait_for_slot(Instant due, const auto& now,
                                                               const auto& sleep_for) {
    using namespace std::chrono_literals;
    constexpr auto window = 2ms;
    constexpr auto minimum_sleep = 1ms;

    auto current = now();
    for (unsigned attempts = 0; current < due; ++attempts) {
        if (attempts == 2) {
            return std::unexpected(Miss::still_early);
        }
        const auto remaining = due - current;
        if (remaining < minimum_sleep) {
            return std::unexpected(Miss::too_short);
        }
        if (!sleep_for(remaining)) {
            return std::unexpected(Miss::sleep_failed);
        }
        current = now();
    }
    if (current - due >= window) {
        return std::unexpected(Miss::too_late);
    }
    return {};
}
}  // namespace sampling
