#pragma once
constexpr int pdTRUE = 1;
constexpr unsigned pdMS_TO_TICKS(unsigned ms) {
    return ms / 10; // 100 Hz on this build
}
void vTaskDelay(unsigned ticks);
