// Only coexist-nack, one SCD40 on I2C_NUM_0 and one sampler task.
// Change the address of the local handle. All transfers and returned
// errors come from the real driver, including its own recovery attempts.
#include <driver/i2c_master.h>
#include <esp_timer.h>
#include <scd4x.h>

#include <cstddef>
#include <cstdint>
#include <cstdio>

extern "C" esp_err_t __real_scd4x_read_measurement(scd4x_t*, scd4x_measurement_t*);
extern "C" esp_err_t __real_scd4x_deinit(scd4x_t**);
extern "C" esp_err_t __real_i2c_master_transmit(i2c_master_dev_handle_t, const std::uint8_t*,
                                                std::size_t, int);

namespace {
constexpr unsigned vacant = 0x63;
constexpr int timeout_ms = 100;
enum class Step { collecting, redirected, retry, done };
Step step{};
unsigned good{};
unsigned address{SCD4X_I2C_ADDR};

void report(const char* action, unsigned target, esp_err_t result, std::int64_t began) {
    const auto elapsed = esp_timer_get_time() - began;
    std::printf("NACK step=%s address=0x%02x result=%d elapsed_us=%lld\n", action, target,
                result, static_cast<long long>(elapsed));
}

bool change(i2c_master_dev_handle_t device, unsigned target) {
    const auto began = esp_timer_get_time();
    const auto result = i2c_master_device_change_address(device, target, timeout_ms);
    report(target == vacant ? "redirect" : "restore", target, result, began);
    if (result != ESP_OK) {
        return false;
    }
    address = target;
    return true;
}

bool redirect(i2c_master_dev_handle_t device) {
    i2c_master_bus_handle_t bus{};
    const auto lookup = i2c_master_get_bus_handle(I2C_NUM_0, &bus);
    if (lookup != ESP_OK) {
        std::printf("NACK step=bus result=%d\n", lookup);
        return false;
    }
    const auto began = esp_timer_get_time();
    const auto result = i2c_master_probe(bus, vacant, timeout_ms);
    report("probe", vacant, result, began);
    // A timeout or an ACK disqualifies this trial. Never send sensor
    // commands to the spare address unless it explicitly NACKed.
    return result == ESP_ERR_NOT_FOUND && change(device, vacant);
}
}  // namespace

extern "C" esp_err_t __wrap_i2c_master_transmit(i2c_master_dev_handle_t device,
                                                const std::uint8_t* data, std::size_t size, int timeout) {
    if (step != Step::redirected && step != Step::retry) {
        return __real_i2c_master_transmit(device, data, size, timeout);
    }
    const auto began = esp_timer_get_time();
    const auto status = __real_i2c_master_transmit(device, data, size, timeout);
    const auto elapsed = esp_timer_get_time() - began;
    const unsigned command = size >= 2 ? (data[0] << 8) | data[1] : 0;
    std::printf("NACK step=tx address=0x%02x command=0x%04x result=%d elapsed_us=%lld\n",
                address, command, status, static_cast<long long>(elapsed));
    return status;
}

extern "C" esp_err_t __wrap_scd4x_read_measurement(scd4x_t* sensor, scd4x_measurement_t* out) {
    if (step == Step::collecting && good == 2) {
        step = redirect(sensor->i2c_dev) ? Step::redirected : Step::done;
    }
    const auto began = esp_timer_get_time();
    const auto result = __real_scd4x_read_measurement(sensor, out);
    if (step == Step::redirected) {
        report("read", address, result, began);
    } else if (step == Step::collecting && result == ESP_OK) {
        ++good;
    }
    return result;
}

extern "C" esp_err_t __wrap_scd4x_deinit(scd4x_t** sensor) {
    if (step != Step::redirected && step != Step::retry) {
        return __real_scd4x_deinit(sensor);
    }
    const auto began = esp_timer_get_time();
    const auto status = __real_scd4x_deinit(sensor);
    report(step == Step::redirected ? "stop" : "retry", address, status, began);
    if (status == ESP_OK) {
        step = Step::done;  // The driver released the sensor and cleared *sensor.
    } else if (step == Step::redirected && change((*sensor)->i2c_dev, SCD4X_I2C_ADDR)) {
        step = Step::retry;  // sample() will retry the retained sensor on the next START.
    }
    return status;
}
