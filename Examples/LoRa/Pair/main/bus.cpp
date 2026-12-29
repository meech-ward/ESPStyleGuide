#include "bus.hpp"

#include <driver/gpio.h>
#include <esp_check.h>
#include <esp_rom_sys.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sx126x_hal.h>

#include <array>
#include <cstdint>
#include <cstring>

namespace wio {
namespace {
constexpr char tag[] = "wio";

struct Pins {
    gpio_num_t clock, miso, mosi, select, reset, busy, rx_enable, dio1;
};

#if CONFIG_IDF_TARGET_ESP32C6
constexpr Pins pins{GPIO_NUM_19, GPIO_NUM_20, GPIO_NUM_18, GPIO_NUM_22,
                    GPIO_NUM_2, GPIO_NUM_21, GPIO_NUM_23, GPIO_NUM_1};
#elif CONFIG_IDF_TARGET_ESP32S3
constexpr Pins pins{GPIO_NUM_7, GPIO_NUM_8, GPIO_NUM_9, GPIO_NUM_41,
                    GPIO_NUM_42, GPIO_NUM_40, GPIO_NUM_38, GPIO_NUM_39};
#else
#error Unsupported Wio carrier
#endif

esp_err_t configure(spi_device_handle_t& radio) {
    gpio_config_t lines{};
    lines.pin_bit_mask = 1ULL << pins.busy;
    lines.mode = GPIO_MODE_INPUT;
    lines.pull_up_en = GPIO_PULLUP_ENABLE;
    ESP_RETURN_ON_ERROR(gpio_config(&lines), tag, "BUSY");
    lines.pin_bit_mask = 1ULL << pins.dio1;
    lines.pull_up_en = GPIO_PULLUP_DISABLE;
    lines.pull_down_en = GPIO_PULLDOWN_ENABLE;
    ESP_RETURN_ON_ERROR(gpio_config(&lines), tag, "DIO1");

    ESP_RETURN_ON_ERROR(gpio_set_level(pins.rx_enable, 0), tag, "RX switch");
    ESP_RETURN_ON_ERROR(gpio_set_level(pins.reset, 0), tag, "reset");
    lines = {};
    lines.pin_bit_mask = (1ULL << pins.rx_enable) | (1ULL << pins.reset);
    lines.mode = GPIO_MODE_OUTPUT;
    ESP_RETURN_ON_ERROR(gpio_config(&lines), tag, "outputs");

    spi_bus_config_t bus{};
    bus.mosi_io_num = pins.mosi;
    bus.miso_io_num = pins.miso;
    bus.sclk_io_num = pins.clock;
    bus.quadwp_io_num = -1;
    bus.quadhd_io_num = -1;
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_DISABLED), tag, "SPI2");

    spi_device_interface_config_t config{};
    config.clock_speed_hz = 1'000'000;
    config.mode = 0;
    config.spics_io_num = pins.select;
    config.queue_size = 1;
    return spi_bus_add_device(SPI2_HOST, &config, &radio);
}

esp_err_t wait_ready() {
    const auto start_us = esp_timer_get_time();
    while (gpio_get_level(pins.busy)) {
        const auto elapsed_us = esp_timer_get_time() - start_us;
        if (elapsed_us >= 100'000) {
            return ESP_ERR_TIMEOUT;
        }
        // Avoid paying a scheduler tick for short BUSY pulses.
        if (elapsed_us >= 100) {
            vTaskDelay(1);
        }
    }
    return ESP_OK;
}

esp_err_t reset_radio() {
    ESP_RETURN_ON_ERROR(gpio_set_level(pins.rx_enable, 0), tag, "RX switch");
    ESP_RETURN_ON_ERROR(gpio_set_level(pins.reset, 0), tag, "assert reset");
    esp_rom_delay_us(200);
    ESP_RETURN_ON_ERROR(gpio_set_level(pins.reset, 1), tag, "release reset");
    vTaskDelay(pdMS_TO_TICKS(10) + 1);
    return wait_ready();
}

esp_err_t exchange(spi_device_handle_t radio, const uint8_t* command, uint16_t command_size,
                   const uint8_t* write, uint8_t* read, uint16_t data_size) {
    // After a result timeout the SDK can still own the descriptor and both
    // buffers. Keep them alive and reject every subsequent transfer.
    static spi_transaction_t transfer;
    alignas(4) static std::array<uint8_t, 64> tx, rx;
    const auto size = static_cast<std::size_t>(command_size) + data_size;
    if (!command || !command_size || (data_size && !write && !read)) {
        return ESP_ERR_INVALID_ARG;
    }
    if (size > tx.size()) {
        return ESP_ERR_INVALID_SIZE;
    }
    ESP_RETURN_ON_ERROR(wait_ready(), tag, "BUSY");

    std::memcpy(tx.data(), command, command_size);
    if (write) {
        std::memcpy(tx.data() + command_size, write, data_size);
    } else {
        std::memset(tx.data() + command_size, SX126X_NOP, data_size);
    }

    transfer = {};
    transfer.length = size * 8;
    transfer.tx_buffer = tx.data();
    transfer.rx_buffer = rx.data();
    constexpr auto wait = pdMS_TO_TICKS(100);
    ESP_RETURN_ON_ERROR(spi_device_queue_trans(radio, &transfer, wait), tag, "queue");
    spi_transaction_t* done{};
    ESP_RETURN_ON_ERROR(spi_device_get_trans_result(radio, &done, wait), tag, "completion");
    if (done != &transfer) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_rom_delay_us(2);  // BUSY can rise up to 600 ns after NSS rises.
    if (read) {
        // The driver includes any command-specific dummy bytes in command_size.
        std::memcpy(read, rx.data() + command_size, data_size);
    }
    return ESP_OK;
}
}  // namespace

esp_err_t Bus::open() {
    if (error_ == ESP_OK) {
        error_ = radio_ ? ESP_ERR_INVALID_STATE : configure(radio_);
    }
    return error_;
}

esp_err_t Bus::receive_path(bool enabled) {
    if (error_ == ESP_OK) {
        error_ = radio_ ? gpio_set_level(pins.rx_enable, enabled) : ESP_ERR_INVALID_STATE;
    }
    return error_;
}

bool Bus::irq() const {
    return gpio_get_level(pins.dio1);
}

// Translate the first SDK failure for the driver and keep the detail for its owner.
struct Hal {
    static sx126x_hal_status_t run(const void* context, auto operation) {
        const auto* bus = static_cast<const Bus*>(context);
        if (!bus || bus->error_ != ESP_OK) {
            return SX126X_HAL_STATUS_ERROR;
        }
        bus->error_ = bus->radio_ ? operation(bus->radio_) : ESP_ERR_INVALID_STATE;
        return bus->error_ == ESP_OK ? SX126X_HAL_STATUS_OK : SX126X_HAL_STATUS_ERROR;
    }
};
}  // namespace wio

extern "C" sx126x_hal_status_t sx126x_hal_reset(const void* context) {
    return wio::Hal::run(context, [](auto) { return wio::reset_radio(); });
}

extern "C" sx126x_hal_status_t sx126x_hal_wakeup(const void* context) {
    // This example never puts the radio to sleep.
    return wio::Hal::run(context, [](auto) { return ESP_ERR_NOT_SUPPORTED; });
}

extern "C" sx126x_hal_status_t sx126x_hal_write(const void* context, const uint8_t* command,
                                                uint16_t command_size, const uint8_t* data,
                                                uint16_t data_size) {
    return wio::Hal::run(context, [=](auto radio) {
        return wio::exchange(radio, command, command_size, data, nullptr, data_size);
    });
}

extern "C" sx126x_hal_status_t sx126x_hal_read(const void* context, const uint8_t* command,
                                               uint16_t command_size, uint8_t* data,
                                               uint16_t data_size) {
    return wio::Hal::run(context, [=](auto radio) {
        return wio::exchange(radio, command, command_size, nullptr, data, data_size);
    });
}
