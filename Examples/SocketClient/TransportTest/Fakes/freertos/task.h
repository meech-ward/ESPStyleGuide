#pragma once
#include "esp_timer.h"
constexpr unsigned uxTaskGetStackHighWaterMark(void*) { return 700; }
void vTaskDelay(unsigned ms);
