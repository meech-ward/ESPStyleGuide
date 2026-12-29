#pragma once
#include <cstdint>
inline std::int64_t clock_ms{};
inline std::int64_t esp_timer_get_time() { return clock_ms * 1000; }
