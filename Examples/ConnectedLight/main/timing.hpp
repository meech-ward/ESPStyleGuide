#pragma once

#include "state.hpp"
#include <algorithm>

namespace light {
// A bench profile measures the intervals on one monotonic clock.
// Times are software observations of the GPIO driver and the timer task.
struct Timing {
    std::int64_t previous_tick{}, previous_write{}, turned_on{};
    std::int64_t max_tick{}, max_gap{}, last_on{}, longest_on{};
    unsigned edges{}, expired_on{}, expired_zero{}, web_cutoffs{}, writes{};
    Peer writer{};
    std::int64_t max_lit_tick{};
    std::uint32_t gap_at{};

    void tick(std::int64_t us) {
        if (previous_tick) {
            const auto gap = us - previous_tick;
            max_tick = std::max(max_tick, gap);
            // Both callbacks must fall in the same lit interval. Boot,
            // idle and the partial interval after ON are excluded.
            if (turned_on && previous_tick >= turned_on) {
                max_lit_tick = std::max(max_lit_tick, gap);
            }
        }
        previous_tick = us;
    }

    void accepted(Peer peer, std::uint32_t sequence, std::int64_t us) {
        if (writer == peer && previous_write && us - previous_write > max_gap) {
            max_gap = us - previous_write;
            gap_at = sequence;
        }
        previous_write = us;
        writer = peer;
        ++writes;
    }

    void edge(bool on, std::int64_t us) {
        ++edges;
        if (on) {
            turned_on = us;
        } else {
            last_on = us - turned_on;
            turned_on = 0;
            longest_on = std::max(longest_on, last_on);
        }
    }
};
}  // namespace light
