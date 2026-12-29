#pragma once

#include <esp_err.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <string_view>

namespace wnb {

// One USB session, one UART owner. Addresses stay on the private bench.
[[nodiscard]] esp_err_t exchange(QueueHandle_t events, std::string_view command);

}  // namespace wnb
