#pragma once

#include <arpa/inet.h>
#include <cstddef>
#include <cstdint>

using esp_err_t = int;
inline constexpr int ESP_OK = 0, ESP_ERR_NO_MEM = 0x101, pdPASS = 1;
inline constexpr unsigned MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2, portMAX_DELAY = ~0u;
using QueueHandle_t = struct Queue*;
using Task = void (*)(void*);

QueueHandle_t xQueueCreate(unsigned length, std::size_t bytes);
int xQueueSend(QueueHandle_t queue, const void* item, unsigned wait);
int xQueueReceive(QueueHandle_t queue, void* item, unsigned wait);
int xTaskCreate(Task task, const char*, unsigned, void*, unsigned, void*);
void vTaskDelay(unsigned ticks);
std::uint32_t bench_wifi_source();
std::uint32_t bench_wifi_generation();

inline unsigned pdMS_TO_TICKS(unsigned ms) { return ms / 10; }
inline std::int64_t esp_timer_get_time() { return 0; }
inline std::size_t heap_caps_get_minimum_free_size(unsigned) { return 0; }
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 0; }
