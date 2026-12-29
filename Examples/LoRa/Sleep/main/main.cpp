#include "cycle.hpp"
#include "../../main/probe.hpp"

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

[[nodiscard]] esp_err_t wait_ready() {
    const auto start = esp_timer_get_time();
    while (gpio_get_level(pins.busy)) {
        const auto elapsed = esp_timer_get_time() - start;
        if (elapsed >= 100'000) {
            return ESP_ERR_TIMEOUT;
        }
        if (elapsed < 2'000) {
            esp_rom_delay_us(10);
        } else {
            vTaskDelay(1);
        }
    }
    return ESP_OK;
}

// Wake is the only transaction that starts while BUSY is high.
enum class Purpose { command, wake };

[[nodiscard]] std::expected<wio::Bytes, Failure> exchange(spi_device_handle_t radio,
                                                         const wio::Step& step,
                                                         Purpose purpose = Purpose::command) {
    if (purpose == Purpose::command && wait_ready() != ESP_OK) {
        return std::unexpected(Failure{"busy", ESP_ERR_TIMEOUT});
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
    if (purpose == Purpose::command && wio::check(step, *reply) != wio::Verdict::ok) {
        std::printf("NAP mismatch where=%s status=%02x payload=%02x\n", step.name,
                    unsigned((*reply)[1]), unsigned((*reply)[2]));
        return std::unexpected(Failure{step.name, ESP_ERR_INVALID_RESPONSE});
    }
    return reply;
}

using namespace nap;
using Result = std::expected<void, Failure>;

constexpr wio::Step standby{"standby", {0x80, 0}};
constexpr wio::Step status{"status", {0xc0, 0}};

Result set_modem(spi_device_handle_t radio, Modem modem) {
    const auto type = static_cast<std::uint8_t>(modem);
    for (const auto& step : {standby, status, wio::Step{"set", {0x8a, type}},
                             wio::Step{"readback", {0x11, 0, 0}, type}}) {
        if (const auto reply = exchange(radio, step); !reply) {
            return std::unexpected(reply.error());
        }
    }
    return {};
}

Result cycle(spi_device_handle_t radio, const Trial trial, unsigned index) {
    if (const auto selected = set_modem(radio, trial.before); !selected) {
        return selected;
    }
    const auto option = static_cast<std::uint8_t>(trial.retention);
    if (const auto sleep = exchange(radio, {"sleep", {0x84, option}}); !sleep) {
        return std::unexpected(sleep.error());
    }
    // Leave the bus alone throughout entry. Two separated samples check
    // why the normal wait-for-ready precondition would strand the host.
    esp_rom_delay_us(1'000);
    const bool entered = gpio_get_level(pins.busy);
    vTaskDelay(pdMS_TO_TICKS(40) + 1);
    if (!entered || !gpio_get_level(pins.busy)) {
        return std::unexpected(Failure{"sleep-busy", ESP_ERR_INVALID_STATE});
    }
    const auto start = esp_timer_get_time();
    if (const auto wake = exchange(radio, status, Purpose::wake); !wake) {
        return std::unexpected(wake.error());
    }
    if (wait_ready() != ESP_OK) {
        return std::unexpected(Failure{"wake-busy", ESP_ERR_TIMEOUT});
    }
    const auto elapsed = esp_timer_get_time() - start;

    // The bytes shifted during the wake pulse do not describe the new state.
    if (const auto ready = exchange(radio, standby); !ready) {
        return std::unexpected(ready.error());
    }
    const auto observed = exchange(radio, status);
    if (!observed) {
        return std::unexpected(observed.error());
    }
    // A present expected value selects the third byte. Report the actual
    // payload even if the chip did not retain the expected packet type.
    const auto read = exchange(radio, {"type", {0x11, 0, 0}, static_cast<std::uint8_t>(trial.expected())});
    if (!read) {
        return std::unexpected(read.error());
    }
    std::printf("NAP step=%u mode=%s before=%u busy=11 ready_us=%lld status=%02x after=%u\n",
                index, option ? "warm" : "cold", unsigned(trial.before),
                static_cast<long long>(elapsed), unsigned((*observed)[1]), unsigned((*read)[2]));
    return {};
}
}  // namespace

extern "C" void app_main() {
    vTaskDelay(pdMS_TO_TICKS(1000));
    std::printf("NAP begin chip=%s carrier=%s elf=", CONFIG_IDF_TARGET, pins.carrier);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");

    const auto radio = open_radio();
    vTaskDelay(pdMS_TO_TICKS(10) + 1);
    unsigned index{};
    for (unsigned round = 0; round < 3; ++round) {
        for (auto trial : trials) {
            if (const auto result = cycle(radio, trial, ++index); !result) {
                std::printf("NAP failed step=%u where=%s error=%d\n", index,
                            result.error().operation, result.error().error);
                return;
            }
        }
    }
    if (const auto restored = set_modem(radio, Modem::lora); !restored) {
        std::printf("NAP failed restore=%s error=%d\n",
                    restored.error().operation, restored.error().error);
        return;
    }
    std::printf("NAP end standby=rc type=1 stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
