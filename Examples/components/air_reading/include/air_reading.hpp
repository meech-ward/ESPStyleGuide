#pragma once

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <scd4x.h>

#include <expected>

namespace air {

// One task owns the device. A pending conversion is ordinary. A failed read
// and a missed deadline must both prevent the client from publishing a value.
[[nodiscard]] inline std::expected<scd4x_measurement_t, esp_err_t> next_reading(scd4x_t& sensor) {
    const auto deadline = esp_timer_get_time() + 12'000'000;
    while (esp_timer_get_time() < deadline) {
        scd4x_measurement_t reading{};
        const auto status = scd4x_read_measurement(&sensor, &reading);
        if (status != ESP_OK && status != ESP_ERR_NOT_FINISHED) {
            return std::unexpected(status);
        }
        if (status == ESP_OK) {
            if (esp_timer_get_time() >= deadline) {
                break;
            }
            return reading;
        }
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    return std::unexpected(ESP_ERR_TIMEOUT);
}

}  // namespace air
