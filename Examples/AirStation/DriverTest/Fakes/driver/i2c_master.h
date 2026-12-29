#pragma once

#include "driver/i2c_types.h"
#include "esp_err.h"
#include <stddef.h>
#include <stdint.h>

esp_err_t i2c_master_transmit(i2c_master_dev_handle_t, const uint8_t *, size_t, int);
esp_err_t i2c_master_receive(i2c_master_dev_handle_t, uint8_t *, size_t, int);
