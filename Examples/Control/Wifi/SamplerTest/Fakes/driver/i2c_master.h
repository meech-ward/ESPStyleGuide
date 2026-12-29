#pragma once

#include <driver/i2c_types.h>
#include <esp_err.h>
#include <stddef.h>
#include <stdint.h>

typedef struct i2c_master_bus_t* i2c_master_bus_handle_t;
enum { I2C_NUM_0 = 0, GPIO_NUM_22 = 22, GPIO_NUM_23 = 23, I2C_CLK_SRC_DEFAULT = 0, I2C_ADDR_BIT_LEN_7 = 0 };

typedef struct {
    int i2c_port, sda_io_num, scl_io_num, clk_source, glitch_ignore_cnt;
} i2c_master_bus_config_t;

typedef struct {
    int dev_addr_length;
    uint16_t device_address;
    uint32_t scl_speed_hz;
} i2c_device_config_t;

#ifdef __cplusplus
extern "C" {
#endif
esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t*, i2c_master_bus_handle_t*);
esp_err_t i2c_master_get_bus_handle(int, i2c_master_bus_handle_t*);
esp_err_t i2c_master_device_change_address(i2c_master_dev_handle_t, uint16_t, int);
esp_err_t i2c_master_probe(i2c_master_bus_handle_t, uint16_t, int);
esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t, const i2c_device_config_t*, i2c_master_dev_handle_t*);
esp_err_t i2c_master_transmit(i2c_master_dev_handle_t, const uint8_t*, size_t, int);
esp_err_t i2c_master_receive(i2c_master_dev_handle_t, uint8_t*, size_t, int);
esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t);
esp_err_t i2c_del_master_bus(i2c_master_bus_handle_t);
#ifdef __cplusplus
}
#endif
