#include "sample.hpp"
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sdkconfig.h>

#if CONFIG_CONTROL_USE_SCD4X
#include <air_reading.hpp>
#include <driver/i2c_master.h>
#include <scd4x.h>

#include <cmath>
#include <cstdio>

namespace {

esp_err_t failure(const char* step, esp_err_t status) {
    std::printf("SAMPLER step=%s error=%d\n", step, status);
    return status;
}

// The sampler task owns this chain. Each borrower must release its handle
// before the next one can go away. A failed step stays pending until START.
struct Source {
    i2c_master_bus_handle_t bus{};
    i2c_master_dev_handle_t device{};
    scd4x_t* sensor{};

    [[nodiscard]] esp_err_t release() {
        if (sensor) {
            const auto stopped = scd4x_deinit(&sensor);  // Clears sensor only on success.
            if (stopped != ESP_OK) {
                return failure("stop", stopped);
            }
        }
        if (device) {
            const auto removed = i2c_master_bus_rm_device(device);
            if (removed != ESP_OK) {
                return failure("remove", removed);
            }
            device = nullptr;
        }
        if (bus) {
            const auto released = i2c_del_master_bus(bus);
            if (released != ESP_OK) {
                return failure("release", released);
            }
            bus = nullptr;
        }
        return ESP_OK;
    }

    [[nodiscard]] esp_err_t acquire() {
        i2c_master_bus_config_t config{};
        config.i2c_port = I2C_NUM_0;
        config.sda_io_num = GPIO_NUM_22;
        config.scl_io_num = GPIO_NUM_23;
        config.clk_source = I2C_CLK_SRC_DEFAULT;
        config.glitch_ignore_cnt = 7;
        const auto created = i2c_new_master_bus(&config, &bus);
        if (created != ESP_OK) {
            return failure("bus", created);
        }

        i2c_device_config_t target{};
        target.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        target.device_address = SCD4X_I2C_ADDR;
        target.scl_speed_hz = 100'000;
        const auto probed = i2c_master_probe(bus, target.device_address, 100);
        if (probed != ESP_OK) {
            return failure("probe", probed);
        }
        const auto added = i2c_master_bus_add_device(bus, &target, &device);
        if (added != ESP_OK) {
            return failure("device", added);
        }
        sensor = scd4x_init(device);
        return sensor ? ESP_OK : failure("init", ESP_FAIL);
    }
};

esp_err_t read_batch(scd4x_t& sensor, unsigned count, Publish publish) {
    const auto started = scd4x_start_periodic_measurement(&sensor);
    if (started != ESP_OK) {
        return failure("start", started);
    }
    while (count) {
        const auto reading = air::next_reading(sensor);
        if (!reading) {
            return failure("read", reading.error());
        }
        publish({.time_ms = static_cast<std::uint64_t>(esp_timer_get_time() / 1000),
                 .ppm = static_cast<unsigned>(reading->co2),
                 .temp_mc = static_cast<int>(std::lround(reading->temperature * 1000)),
                 .rh_milli = static_cast<int>(std::lround(reading->humidity * 1000))});
        --count;
    }
    return ESP_OK;
}

}  // namespace

esp_err_t sample(unsigned count, Publish publish) {
    static Source source;
    if (const auto pending = source.release(); pending != ESP_OK) {
        return pending;
    }
    auto status = source.acquire();
    if (status == ESP_OK) {
        status = read_batch(*source.sensor, count, publish);
    }
    const auto cleanup = source.release();
    return status == ESP_OK ? cleanup : status;
}
#else
esp_err_t sample(unsigned count, Publish publish) {
    for (unsigned i = 0; i < count; ++i) {
        vTaskDelay(pdMS_TO_TICKS(100));
        // Equal adjacent values must still create distinct history rows.
        publish({.time_ms = static_cast<std::uint64_t>(esp_timer_get_time() / 1000),
                 .ppm = 500 + (i / 2) % 10, .temp_mc = 25'000, .rh_milli = 42'000});
    }
    return ESP_OK;
}
#endif
