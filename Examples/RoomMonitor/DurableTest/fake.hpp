#pragma once

#include "../Archive/fake.hpp"

inline constexpr int ESP_FAIL = -1;
using TaskHandle_t = Task;
void vTaskDelete(TaskHandle_t);
bool bench_wifi_online() noexcept;
