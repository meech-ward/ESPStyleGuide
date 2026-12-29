#pragma once
inline constexpr int pdPASS = 1;
int xTaskCreate(void (*entry)(void*), const char*, unsigned, void* context, unsigned, void*);
unsigned uxTaskGetStackHighWaterMark(void*);
void vTaskDelete(void*);
