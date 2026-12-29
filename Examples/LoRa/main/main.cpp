#include "probe.hpp"

#include <driver/gpio.h>
#include <driver/spi_master.h>
#include <esp_app_desc.h>
#include <esp_err.h>
#include <esp_rom_sys.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <cstdio>
#include <expected>

namespace {
struct Pins {
    const char* carrier;
    gpio_num_t clock, miso, mosi, select, reset, busy, rx_enable;
};

#if CONFIG_IDF_TARGET_ESP32C6
constexpr Pins pins{"header", GPIO_NUM_19, GPIO_NUM_20, GPIO_NUM_18, GPIO_NUM_22,
                    GPIO_NUM_2, GPIO_NUM_21, GPIO_NUM_23};
#elif CONFIG_IDF_TARGET_ESP32S3
constexpr Pins pins{"b2b", GPIO_NUM_7, GPIO_NUM_8, GPIO_NUM_9, GPIO_NUM_41,
                    GPIO_NUM_42, GPIO_NUM_40, GPIO_NUM_38};
#else
#error Unsupported board
#endif

// This is the only device on SPI2 and owns it until reset. A setup failure
// prevents the entire application from running. A missing radio ends the probe.
spi_device_handle_t open_radio() {
    gpio_config_t lines{};
    lines.pin_bit_mask = 1ULL << pins.busy;
    lines.mode = GPIO_MODE_INPUT;
    lines.pull_up_en = GPIO_PULLUP_ENABLE;
    ESP_ERROR_CHECK(gpio_config(&lines));
    lines = {};
    lines.pin_bit_mask = (1ULL << pins.rx_enable) | (1ULL << pins.reset);
    lines.mode = GPIO_MODE_OUTPUT;
    ESP_ERROR_CHECK(gpio_config(&lines));
    ESP_ERROR_CHECK(gpio_set_level(pins.rx_enable, 0));
    ESP_ERROR_CHECK(gpio_set_level(pins.reset, 0));

    spi_bus_config_t bus{};
    bus.mosi_io_num = pins.mosi;
    bus.miso_io_num = pins.miso;
    bus.sclk_io_num = pins.clock;
    bus.quadwp_io_num = -1;
    bus.quadhd_io_num = -1;
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_DISABLED));

    spi_device_interface_config_t config{};
    config.clock_speed_hz = 1'000'000;
    config.mode = 0;
    config.spics_io_num = pins.select;
    config.queue_size = 1;
    spi_device_handle_t radio{};
    ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &config, &radio));
    esp_rom_delay_us(200);
    ESP_ERROR_CHECK(gpio_set_level(pins.reset, 1));
    return radio;
}

struct Failure {
    const char* operation;
    esp_err_t error;
};

[[nodiscard]] std::expected<wio::Bytes, Failure> exchange(spi_device_handle_t radio,
                                                          const wio::Step& step) {
    const auto deadline_us = esp_timer_get_time() + 100'000;
    while (gpio_get_level(pins.busy)) {
        if (esp_timer_get_time() >= deadline_us) {
            return std::unexpected(Failure{"busy", ESP_ERR_TIMEOUT});
        }
        vTaskDelay(1);
    }

    // A timed-out result may still be using both buffers. Stop on the first
    // error. The descriptor and its inline bytes stay live until reset.
    static spi_transaction_t transfer;
    transfer = {};
    transfer.flags = SPI_TRANS_USE_TXDATA | SPI_TRANS_USE_RXDATA;
    transfer.length = step.size() * 8;
    std::copy_n(step.bytes.begin(), step.size(), transfer.tx_data);
    constexpr auto wait = pdMS_TO_TICKS(100);
    const auto queued = spi_device_queue_trans(radio, &transfer, wait);
    if (queued != ESP_OK) {
        return std::unexpected(Failure{"queue", queued});
    }
    spi_transaction_t* completed{};
    const auto result = spi_device_get_trans_result(radio, &completed, wait);
    if (result != ESP_OK) {
        return std::unexpected(Failure{"result", result});
    }
    if (completed != &transfer) {
        return std::unexpected(Failure{"descriptor", ESP_ERR_INVALID_STATE});
    }
    esp_rom_delay_us(2);  // BUSY can rise up to 600 ns after NSS rises.
    std::expected<wio::Bytes, Failure> reply;
    std::copy_n(completed->rx_data, step.size(), reply->begin());
    return reply;
}

const char* label(wio::Verdict verdict) {
    switch (verdict) {
        case wio::Verdict::ok: return "ok";
        case wio::Verdict::wrong_mode: return "mode";
        case wio::Verdict::command_error: return "command";
        case wio::Verdict::wrong_type: return "type";
    }
    return "unknown";
}
}  // namespace

extern "C" void app_main() {
    vTaskDelay(pdMS_TO_TICKS(1000));
    std::printf("WIO begin chip=%s carrier=%s reset=%d busy=%d cs=%d elf=",
                CONFIG_IDF_TARGET, pins.carrier, pins.reset, pins.busy, pins.select);
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::puts("");

    const auto radio = open_radio();
    vTaskDelay(pdMS_TO_TICKS(10) + 1);
    for (const auto& step : wio::sequence) {
        const auto reply = exchange(radio, step);
        if (!reply) {
            std::printf("WIO failed step=%s operation=%s error=%d\n",
                        step.name, reply.error().operation, reply.error().error);
            return;
        }
        const auto verdict = wio::check(step, *reply);
        std::printf("WIO step=%s rx=%02x%02x%02x result=%s\n", step.name,
                    (*reply)[0], (*reply)[1], (*reply)[2], label(verdict));
        if (verdict != wio::Verdict::ok) {
            return;
        }
    }
    std::puts("WIO ready mode=standby-rc type=lora");
}
