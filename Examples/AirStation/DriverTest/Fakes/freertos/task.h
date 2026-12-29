#pragma once

#include "freertos/FreeRTOS.h"

static TickType_t ticks;

static inline TickType_t xTaskGetTickCount(void) {
    return ticks;
}

static inline void vTaskDelay(TickType_t delay) {
    ticks += delay;
}
