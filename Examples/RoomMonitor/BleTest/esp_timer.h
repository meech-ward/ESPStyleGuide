#pragma once

// Advance from the test. Match the device's printf type.
inline long long now_us{};
inline long long esp_timer_get_time() { return now_us; }
