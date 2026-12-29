#include "bus.hpp"

#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iterator>

using namespace sensor_bus;

constexpr unsigned unacknowledged[]{0xe4b8, 0x36f6, 0x3f86, 0x3f86, 0x36f6, 0x3f86};

struct i2c_master_bus_t {};
struct i2c_master_dev_t {};

extern "C" void* sensor_alloc(std::size_t size) {
    assert(device && !context);
    if (fault == Fault::allocation) {
        return nullptr;
    }
    context = std::malloc(size);
    assert(context);
    return context;
}

extern "C" void sensor_free(void* ptr) {
    assert(device && ptr && ptr == context);
    std::free(context);
    context = nullptr;
}

std::int64_t esp_timer_get_time() { return std::int64_t{ticks} * 10'000; }
TickType_t xTaskGetTickCount() { return ticks; }
void vTaskDelay(TickType_t delay) {
    ticks += delay;
    if (after_delay) {
        after_delay(delay);
    }
}

esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t* config, i2c_master_bus_handle_t* out) {
    assert(!bus && config->i2c_port == I2C_NUM_0 && config->sda_io_num == 22 && config->scl_io_num == 23);
    if (fault == Fault::bus) {
        return ESP_ERR_NO_MEM;
    }
    ++opened;
    bus = *out = new i2c_master_bus_t;
    return ESP_OK;
}

esp_err_t i2c_master_get_bus_handle(int port, i2c_master_bus_handle_t* out) {
    assert(port == I2C_NUM_0 && bus && device);
    *out = bus;
    return ESP_OK;
}

esp_err_t i2c_master_device_change_address(i2c_master_dev_handle_t handle, std::uint16_t address, int timeout) {
    assert(device && handle == device && timeout > 0 && measuring && published == 2);
    ++changes;
    if (address == 0x63) {
        assert(target == 0x62 && probes == 1 && spare_probe == ESP_ERR_NOT_FOUND);
        if (fail_change) {
            return ESP_ERR_TIMEOUT;
        }
    } else {
        assert(address == 0x62 && target == 0x63 && missed == std::size(unacknowledged));
        retry_stop = true;
    }
    target = address;
    return ESP_OK;
}

esp_err_t i2c_master_probe(i2c_master_bus_handle_t handle, std::uint16_t address, int timeout) {
    assert(bus && handle == bus && timeout > 0);
    if (address == 0x63) {
        assert(published == 2 && measuring);
        ++probes;
        return spare_probe;
    }
    assert(address == 0x62);
    return present ? ESP_OK : ESP_ERR_NOT_FOUND;
}

esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t handle, const i2c_device_config_t* config,
                                   i2c_master_dev_handle_t* out) {
    assert(bus && handle == bus && !device && config->device_address == 0x62);
    if (fault == Fault::add) {
        return ESP_ERR_NO_MEM;
    }
    device = *out = new i2c_master_dev_t;
    return ESP_OK;
}

esp_err_t i2c_master_transmit(i2c_master_dev_handle_t handle, const std::uint8_t* data,
                             std::size_t size, int timeout) {
    assert(device && handle == device && context && size == 2 && timeout > 0);
    if (!present) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    command = (data[0] << 8) | data[1];
    if (target == 0x63) {
        assert(missed < std::size(unacknowledged) && command == unacknowledged[missed]);
        ++missed;
        return ESP_ERR_INVALID_RESPONSE;
    }
    if (retry_stop) {
        assert(measuring && opened == 1 && published == 0 && command == 0x3f86);
        retry_stop = false;
    }
    if (command == 0x36f6 || (command == 0x21b1 && fault == Fault::start)) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    if (command == 0x21b1) {
        ++starts;
        measuring = true;
        ready_at = ticks + pdMS_TO_TICKS(5000);
    } else if (command == 0x3f86) {
        measuring = false;
    } else {
        assert(command == 0x202f || command == 0xe4b8 || command == 0xec05);
    }
    return ESP_OK;
}

esp_err_t i2c_master_receive(i2c_master_dev_handle_t handle, std::uint8_t* data,
                            std::size_t size, int timeout) {
    assert(device && handle == device && context && timeout > 0 && present);
    // CRC-protected replies shared with the AirStation driver replay.
    constexpr std::uint8_t variant[]{0x14, 0x40, 0x51};
    constexpr std::uint8_t busy[]{0x80, 0x00, 0xa2};
    constexpr std::uint8_t ready[]{0x80, 0x01, 0x93};
    constexpr std::uint8_t measurement[]{0x01, 0xf4, 0x33, 0x66, 0x67, 0xa2, 0x5e, 0xb9, 0x3c};
    if (command == 0x202f) {
        assert(size == sizeof variant);
        std::memcpy(data, variant, size);
    } else if (command == 0xe4b8) {
        assert(size == sizeof busy && measuring);
        std::memcpy(data, !stalled && ticks >= ready_at ? ready : busy, size);
    } else {
        assert(command == 0xec05 && size == sizeof measurement && measuring && ticks >= ready_at);
        ready_at += pdMS_TO_TICKS(5000);
        std::memcpy(data, measurement, size);
        if (corrupt_and_unplug) {
            data[2] ^= 1;
            present = false;
            corrupt_and_unplug = false;
        }
    }
    command = 0;
    return ESP_OK;
}

esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t handle) {
    assert(device && handle == device && !context);
    if (fault == Fault::remove) {
        return ESP_ERR_INVALID_STATE;
    }
    delete device;
    device = nullptr;
    return ESP_OK;
}

esp_err_t i2c_del_master_bus(i2c_master_bus_handle_t handle) {
    assert(bus && handle == bus && !device);
    if (fault == Fault::release) {
        return ESP_ERR_INVALID_STATE;
    }
    delete bus;
    bus = nullptr;
    return ESP_OK;
}
