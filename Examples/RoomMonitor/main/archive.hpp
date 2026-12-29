#pragma once

#include "outbox_status.hpp"

#include <esp_err.h>

#include <cstdint>

namespace room {
struct Reading;

namespace archive {

struct Stats {
    std::uint32_t queued;  // Includes the active job.
    std::uint32_t sent;
    std::uint32_t dropped;
    std::uint32_t failed;
    std::uint32_t retries;
    OutboxStatus outbox{};
};

enum class Offer { queued, full, no_source, unavailable, changed };

[[nodiscard]] constexpr const char* label(Offer result) {
    switch (result) {
        case Offer::queued: return "queued";
        case Offer::full: return "full";
        case Offer::no_source: return "no_source";
        case Offer::unavailable: return "unavailable";
        case Offer::changed: return "changed";
    }
    return "unknown";
}

// Start once before the sampler. An offer only transfers a RAM copy.
// The ordinary worker needs a destination. The durable profile can store first.
[[nodiscard]] esp_err_t start();
[[nodiscard]] Offer offer(std::uint64_t boot, const Reading& reading);
[[nodiscard]] Stats stats();

}  // namespace archive
}  // namespace room
