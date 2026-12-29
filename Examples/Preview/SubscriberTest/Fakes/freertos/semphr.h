#pragma once
#include <freertos/FreeRTOS.h>
#include <mutex>

using portMUX_TYPE = std::mutex;
#define portMUX_INITIALIZER_UNLOCKED {}
#define portENTER_CRITICAL(guard) (guard)->lock()
#define portEXIT_CRITICAL(guard) (guard)->unlock()

struct StaticSemaphore_t { bool given{}; };
using SemaphoreHandle_t = StaticSemaphore_t*;
inline constexpr bool pdTRUE = true;
inline auto xSemaphoreCreateBinaryStatic(StaticSemaphore_t* storage) { return storage; }
inline void xSemaphoreGive(SemaphoreHandle_t ready) { ready->given = true; }
inline bool xSemaphoreTake(SemaphoreHandle_t ready, TickType_t) {
    const bool given = ready->given;
    ready->given = false;
    return given;
}
