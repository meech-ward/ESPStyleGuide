#include <air_reading.hpp>
#include <driver/i2c_master.h>
#include <esp_err.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <scd4x.h>

#include <cinttypes>
#include <cstdio>

namespace {

// XIAO header labels D4 and D5. Keep the console on native USB.
#if CONFIG_IDF_TARGET_ESP32C6
constexpr auto sda = GPIO_NUM_22;
constexpr auto scl = GPIO_NUM_23;
#elif CONFIG_IDF_TARGET_ESP32S3
constexpr auto sda = GPIO_NUM_5;
constexpr auto scl = GPIO_NUM_6;
#else
#error "Choose the XIAO ESP32C6 or ESP32S3 pinout."
#endif

constexpr unsigned sample_count = 6;

void report_error(const char* step, esp_err_t status) {
    std::printf("AIR step=%s error=%s code=%d\n", step, esp_err_to_name(status), status);
}

[[nodiscard]] bool succeeded(const char* step, esp_err_t status) {
    if (status != ESP_OK) {
        report_error(step, status);
        return false;
    }
    return true;
}

[[nodiscard]] bool observe(scd4x_t& sensor) {
    if (!succeeded("start", scd4x_start_periodic_measurement(&sensor))) {
        return false;
    }
    const auto started = esp_timer_get_time();
    for (unsigned sequence = 1; sequence <= sample_count; ++sequence) {
        const auto reading = air::next_reading(sensor);
        if (!reading) {
            report_error("read", reading.error());
            return false;
        }
        const auto elapsed_ms = (esp_timer_get_time() - started) / 1000;
        std::printf("AIR sample=%u elapsed_ms=%" PRId64 " co2_ppm=%.0f temp_c=%.2f rh_pct=%.2f\n",
                    sequence, elapsed_ms, reading->co2, reading->temperature, reading->humidity);
    }
    return true;
}

[[nodiscard]] bool run() {
    i2c_master_bus_config_t bus_config{};
    bus_config.i2c_port = I2C_NUM_0;
    bus_config.sda_io_num = sda;
    bus_config.scl_io_num = scl;
    bus_config.clk_source = I2C_CLK_SRC_DEFAULT;
    bus_config.glitch_ignore_cnt = 7;
    i2c_master_bus_handle_t bus{};
    if (!succeeded("bus", i2c_new_master_bus(&bus_config, &bus))) {
        return false;
    }

    i2c_device_config_t config{};
    config.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    config.device_address = SCD4X_I2C_ADDR;
    config.scl_speed_hz = 100'000;
    i2c_master_dev_handle_t device{};
    bool complete = false;
    if (succeeded("probe", i2c_master_probe(bus, config.device_address, 100)) &&
        succeeded("device", i2c_master_bus_add_device(bus, &config, &device))) {
        auto* sensor = scd4x_init(device);
        if (sensor) {
            complete = observe(*sensor);
            // A failed stop leaves the driver allocated and still borrowing the device.
            // End this one-shot test without invalidating the underlying handles.
            if (!succeeded("stop", scd4x_deinit(&sensor))) {
                return false;
            }
        } else {
            std::puts("AIR step=init error=no_sensor_context");
        }
        if (!succeeded("remove", i2c_master_bus_rm_device(device))) {
            return false;
        }
    }
    return succeeded("release", i2c_del_master_bus(bus)) && complete;
}

}  // namespace

extern "C" void app_main() {
    vTaskDelay(pdMS_TO_TICKS(1500));
    std::printf("AIR target=%s sda=%d scl=%d address=0x%02x\n", CONFIG_IDF_TARGET,
                static_cast<int>(sda), static_cast<int>(scl), SCD4X_I2C_ADDR);
    std::puts(run() ? "AIR PASS" : "AIR FAIL");
    std::fflush(stdout);
}
