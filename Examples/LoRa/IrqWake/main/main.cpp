#include "radio.hpp"

#include <driver/gpio.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_sleep.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sx126x.h>

#include <array>
#include <cstdio>
#include <expected>
#include <string_view>

namespace {
#if CONFIG_IDF_TARGET_ESP32S3
constexpr auto dio1 = GPIO_NUM_39;
constexpr auto carrier = "b2b";
#elif CONFIG_IDF_TARGET_ESP32C6
constexpr auto dio1 = GPIO_NUM_1;
constexpr auto carrier = "header";
#endif

enum class Path { connected, masked, pending };
struct Trial {
    Path path;
    unsigned rx_ms;
};
constexpr std::array plan{
    Trial{Path::connected, 150}, Trial{Path::masked, 150},
    Trial{Path::connected, 300}, Trial{Path::pending, 150},
};
constexpr unsigned rounds = 3;
constexpr auto ok = SX126X_STATUS_OK;
constexpr auto timeout = SX126X_IRQ_TIMEOUT;
constexpr auto gpio = 1U << ESP_SLEEP_WAKEUP_GPIO;
constexpr auto timer = 1U << ESP_SLEEP_WAKEUP_TIMER;

struct Sample {
    const char* cause;
    long long elapsed_us;
    bool high;
    sx126x_irq_mask_t irq;
    bool after_clear;
};

using pairlab::Result;
using Results = std::array<Sample, plan.size() * rounds>;

Result<void> observe(wio::Bus& bus, Trial trial, Sample& sample) {
    // Keep the IRQ enabled inside the chip even when its external route is masked.
    const bool routed = trial.path != Path::masked;
    if (sx126x_set_dio_irq_params(&bus, timeout, routed ? timeout : SX126X_IRQ_NONE, 0, 0) != ok ||
        bus.irq() || bus.receive_path(true) != ESP_OK || sx126x_set_rx(&bus, trial.rx_ms) != ok) {
        return std::unexpected("start");
    }
    if (trial.path == Path::pending) {
        vTaskDelay(pdMS_TO_TICKS(trial.rx_ms + 100));
    }
    if (esp_sleep_enable_timer_wakeup(500'000) != ESP_OK) {
        return std::unexpected("timer");
    }
    // A level that is already high needs service now. If it rises just
    // after the test, high-level wake is still armed. Check entry separately.
    if (bus.irq()) {
        sample.cause = "pending";
    } else {
        const auto before = esp_timer_get_time();
        const auto result = esp_light_sleep_start();
        sample.elapsed_us = esp_timer_get_time() - before;
        if (result != ESP_OK) {
            return std::unexpected("sleep-entry");
        }
        const auto causes = esp_sleep_get_wakeup_causes();
        if (causes != timer && causes != gpio) {
            return std::unexpected("ambiguous-wake");
        }
        sample.cause = causes == timer ? "timer" : "gpio";
    }

    sample.high = bus.irq();
    if (sx126x_get_and_clear_irq_status(&bus, &sample.irq) != ok ||
        sx126x_set_standby(&bus, SX126X_STANDBY_CFG_RC) != ok || bus.receive_path(false) != ESP_OK) {
        return std::unexpected("acknowledge");
    }
    sample.after_clear = bus.irq();
    if (sample.after_clear || sample.irq != timeout) {
        return std::unexpected("radio-event");
    }
    return {};
}

Result<void> run(wio::Bus& bus, Results& results) {
    if (bus.open() != ESP_OK) {
        return std::unexpected("spi");
    }
    if (const auto configured = pairlab::configure(bus); !configured) {
        return configured;
    }
    if (gpio_wakeup_enable(dio1, GPIO_INTR_HIGH_LEVEL) != ESP_OK ||
        esp_sleep_enable_gpio_wakeup() != ESP_OK) {
        return std::unexpected("gpio-wake");
    }
    for (std::size_t i = 0; i < results.size(); ++i) {
        if (const auto result = observe(bus, plan[i % plan.size()], results[i]); !result) {
            return result;
        }
    }
    sx126x_chip_status_t state{};
    if (sx126x_get_status(&bus, &state) != ok || state.chip_mode != SX126X_CHIP_MODE_STBY_RC) {
        return std::unexpected("standby");
    }
    return {};
}

void identify(const char* stage) {
    std::printf("IRQ %s chip=%s carrier=%s elf=", stage, CONFIG_IDF_TARGET, carrier);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
}

void report(const Results& rows, const Result<void>& result) {
    identify("begin");
    for (std::size_t i = 0; i < rows.size() && rows[i].cause; ++i) {
        const auto [path, ms] = plan[i % plan.size()];
        const auto& [cause, us, high, irq, clear] = rows[i];
        std::printf("IRQ step=%u route=%s rx_ms=%u cause=%s elapsed_us=%lld dio=%u irq=%04x clear=%u\n",
                    unsigned(i + 1), path == Path::masked ? "off" : "on", ms, cause, us,
                    unsigned(high), unsigned(irq), unsigned(clear));
    }
    if (!result) {
        std::printf("IRQ failed where=%s\n", result.error());
        return;
    }
    std::printf("IRQ end standby=rc stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    identify("idle");
    std::fflush(stdout);

    wio::Bus bus;
    Results rows{};
    Result<void> result;
    bool finished{};
    std::array<char, 5> line{};
    std::size_t size{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (size < line.size()) {
                line[size++] = c;
            }
            continue;
        }
        const std::string_view command{line.data(), size};
        if (!finished && command == "RUN") {
            std::puts("IRQ armed");
            std::fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(750));
            result = run(bus, rows);
            finished = true;
        } else if (finished && command == "SHOW") {
            report(rows, result);
        } else if (size) {
            std::puts("IRQ rejected");
        }
        size = 0;
        std::fflush(stdout);
    }
}
