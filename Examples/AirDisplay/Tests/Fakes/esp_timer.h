#pragma once
#include <cstdint>

inline std::int64_t clock_us{};
inline std::int64_t esp_timer_get_time() {
    return clock_us;
}
