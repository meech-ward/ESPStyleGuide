#pragma once
#include <esp_err.h>

esp_err_t esp_nimble_enable(void* host);
inline void nimble_port_run() {}
inline void nimble_port_freertos_deinit() {}
