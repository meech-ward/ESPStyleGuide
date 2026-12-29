#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <esp_err.h>

#ifdef __cplusplus
extern "C" {
#endif
typedef struct {
    uint8_t value;
    bool saved;
} setting_t;

esp_err_t load_reference(uint8_t fallback, setting_t *setting);
#ifdef __cplusplus
}
#endif
