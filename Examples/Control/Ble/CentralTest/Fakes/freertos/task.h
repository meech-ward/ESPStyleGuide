#pragma once

#include <freertos/FreeRTOS.h>
#include <cassert>

#define ESP_ERROR_CHECK(expression) assert((expression) == 0)
enum { ESP_OK = 0, ESP_ERR_NO_MEM };
inline TickType_t xTaskGetTickCount() { return 0; }
inline void vTaskDelay(TickType_t) {}
inline bool xTaskDelayUntil(TickType_t*, TickType_t) { return true; }
