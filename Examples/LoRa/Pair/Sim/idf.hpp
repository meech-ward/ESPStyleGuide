#pragma once

#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>

#ifdef NDEBUG
#error This simulator checks each operation with assert
#endif

using esp_err_t = int;
using gpio_num_t = int;
using spi_device_handle_t = void*;
enum {
    ESP_OK, ESP_ERR_TIMEOUT, ESP_ERR_INVALID_ARG, ESP_ERR_INVALID_STATE,
    ESP_ERR_INVALID_SIZE, ESP_ERR_NOT_SUPPORTED, SPI_DMA_DISABLED, SPI2_HOST,
    GPIO_MODE_INPUT, GPIO_MODE_OUTPUT, GPIO_PULLDOWN_ENABLE, GPIO_PULLUP_DISABLE, GPIO_PULLUP_ENABLE,
    GPIO_NUM_1 = 1, GPIO_NUM_2, GPIO_NUM_7 = 7, GPIO_NUM_8, GPIO_NUM_9,
    GPIO_NUM_18 = 18, GPIO_NUM_19, GPIO_NUM_20, GPIO_NUM_21, GPIO_NUM_22, GPIO_NUM_23,
    GPIO_NUM_38 = 38, GPIO_NUM_39, GPIO_NUM_40, GPIO_NUM_41, GPIO_NUM_42,
};
#define ESP_RETURN_ON_ERROR(op, tag, msg) do { \
    (void)(tag); const auto code = (op); if (code != ESP_OK) { return code; } \
} while (false)

struct gpio_config_t { uint64_t pin_bit_mask; int mode, pull_up_en, pull_down_en; };
struct spi_bus_config_t { int mosi_io_num, miso_io_num, sclk_io_num, quadwp_io_num, quadhd_io_num; };
struct spi_device_interface_config_t { int clock_speed_hz, mode, spics_io_num, queue_size; };
struct spi_transaction_t { std::size_t length; const void* tx_buffer; void* rx_buffer; };

namespace sim {
enum class Fault { none, queue, descriptor, timeout };
inline Fault fault{};
inline int levels[64]{};
inline int64_t now_us{};
inline int queued{};
inline spi_transaction_t* last{};
inline std::array<uint8_t, 64> response{};
}  // namespace sim

inline esp_err_t gpio_config(const gpio_config_t*) { return ESP_OK; }
inline esp_err_t gpio_set_level(int pin, int value) {
    sim::levels[pin] = value;
    return ESP_OK;
}
inline int gpio_get_level(int pin) { return sim::levels[pin]; }
inline int64_t esp_timer_get_time() { return sim::now_us++; }
inline void esp_rom_delay_us(int us) { sim::now_us += us; }
inline void vTaskDelay(int ticks) { sim::now_us += 10'000 * ticks; }
constexpr int pdMS_TO_TICKS(int ms) { return ms / 10; }

inline esp_err_t spi_bus_initialize(int bus, const spi_bus_config_t*, int dma) {
    assert(bus == SPI2_HOST && dma == SPI_DMA_DISABLED);
    return ESP_OK;
}
inline esp_err_t spi_bus_add_device(int, const spi_device_interface_config_t* cfg, spi_device_handle_t* out) {
    assert(cfg->mode == 0 && cfg->clock_speed_hz == 1'000'000 && cfg->queue_size == 1);
    *out = &sim::queued;
    return ESP_OK;
}
inline esp_err_t spi_device_queue_trans(void*, spi_transaction_t* request, int ticks) {
    assert(ticks == 10 && request->length <= 64 * 8 && request->length % 8 == 0);
    ++sim::queued;
    sim::last = request;
    return sim::fault == sim::Fault::queue ? ESP_ERR_TIMEOUT : ESP_OK;
}
inline esp_err_t spi_device_get_trans_result(void*, spi_transaction_t** done, int ticks) {
    assert(ticks == 10 && sim::last);
    if (sim::fault == sim::Fault::timeout) {
        return ESP_ERR_TIMEOUT;
    }
    std::memcpy(sim::last->rx_buffer, sim::response.data(), sim::last->length / 8);
    *done = sim::fault == sim::Fault::descriptor ? nullptr : sim::last;
    return ESP_OK;
}
