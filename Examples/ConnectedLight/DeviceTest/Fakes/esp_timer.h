#pragma once
#include <cstdint>
inline std::int64_t clock_us{};
inline unsigned clock_reads{};
inline std::int64_t esp_timer_get_time() {
    ++clock_reads;
    return clock_us;
}
