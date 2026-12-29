#pragma once
#include <freertos/FreeRTOS.h>

#ifdef __cplusplus
extern "C" {
#endif
TickType_t xTaskGetTickCount(void);
void vTaskDelay(TickType_t ticks);
#ifdef __cplusplus
}
#endif
