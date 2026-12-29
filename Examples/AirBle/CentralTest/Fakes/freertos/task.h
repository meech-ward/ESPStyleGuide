#pragma once

#include <cassert>

#define ESP_ERROR_CHECK(expression) assert((expression) == 0)
enum { ESP_OK = 0, ESP_ERR_NO_MEM };
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 0; }
int xTaskCreate(void (*entry)(void*), const char*, unsigned, void*, unsigned, void*);
