#include "panel.hpp"
#ifdef AIR_TOUCH
#include "touch_panel.hpp"
#include <atomic>
#endif

#include <driver/gpio.h>
#include <driver/i2c_master.h>
#include <driver/spi_master.h>
#include <esp_attr.h>
#include <esp_lcd_gc9a01.h>
#include <esp_lcd_io_spi.h>
#include <esp_lcd_panel_ops.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <cstdio>

namespace air {
namespace {

constexpr auto touch_irq = GPIO_NUM_17;   // D7
constexpr auto backlight = GPIO_NUM_16;   // D6
constexpr auto chsc6x = 0x2e;
i2c_master_dev_handle_t touch{};
esp_lcd_panel_handle_t panel{};
DMA_ATTR Strip stripe;
static_assert(sizeof(stripe) == 4800 && width % rows == 0);

bool transfer_done(esp_lcd_panel_io_handle_t, esp_lcd_panel_io_event_data_t*, void* task) {
    BaseType_t wake = pdFALSE;
    vTaskNotifyGiveFromISR(static_cast<TaskHandle_t>(task), &wake);
    return wake == pdTRUE;
}

void setup_spi() {
    spi_bus_config_t bus{};
    bus.sclk_io_num = GPIO_NUM_19;  // D8
    bus.mosi_io_num = GPIO_NUM_18;  // D10
    bus.miso_io_num = -1;
    bus.quadwp_io_num = -1;
    bus.quadhd_io_num = -1;
    bus.data4_io_num = bus.data5_io_num = bus.data6_io_num = bus.data7_io_num = -1;
    bus.max_transfer_sz = sizeof(stripe);
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));

    esp_lcd_panel_io_spi_config_t io{};
    io.cs_gpio_num = GPIO_NUM_1;    // D1
    io.dc_gpio_num = GPIO_NUM_21;   // D3
    io.pclk_hz = 20'000'000;
    io.trans_queue_depth = 1;
    io.lcd_cmd_bits = io.lcd_param_bits = 8;
    io.on_color_trans_done = transfer_done;
    io.user_ctx = xTaskGetCurrentTaskHandle();

    esp_lcd_panel_io_handle_t handle{};
    ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi(SPI2_HOST, &io, &handle));
    esp_lcd_panel_dev_config_t config{};
    config.reset_gpio_num = GPIO_NUM_NC;
    config.rgb_ele_order = LCD_RGB_ELEMENT_ORDER_BGR;
    config.bits_per_pixel = 16;
    ESP_ERROR_CHECK(esp_lcd_new_panel_gc9a01(handle, &config, &panel));
    ESP_ERROR_CHECK(esp_lcd_panel_reset(panel));
    ESP_ERROR_CHECK(esp_lcd_panel_init(panel));
    ESP_ERROR_CHECK(esp_lcd_panel_invert_color(panel, true));
    ESP_ERROR_CHECK(esp_lcd_panel_mirror(panel, true, false));
    ESP_ERROR_CHECK(esp_lcd_panel_disp_on_off(panel, true));
    ESP_ERROR_CHECK(gpio_set_level(backlight, 1));
    ESP_ERROR_CHECK(gpio_set_direction(backlight, GPIO_MODE_OUTPUT));
}
}  // namespace

PanelStatus start_panel() {
    i2c_master_bus_config_t bus{};
    bus.i2c_port = I2C_NUM_0;
    bus.sda_io_num = GPIO_NUM_22;    // D4
    bus.scl_io_num = GPIO_NUM_23;    // D5
    bus.clk_source = I2C_CLK_SRC_DEFAULT;
    bus.glitch_ignore_cnt = 7;
    bus.flags.enable_internal_pullup = true;
    i2c_master_bus_handle_t handle{};
    ESP_ERROR_CHECK(i2c_new_master_bus(&bus, &handle));
    const auto touch_status = i2c_master_probe(handle, chsc6x, 100);
    std::optional<esp_err_t> clock_status;
#ifdef AIR_PANEL
    // The LCD uses SPI. A sleeping touch controller must not keep it dark.
    // Address-only diagnostic for the PCF8563 on the fitted board.
    clock_status = i2c_master_probe(handle, 0x51, 100);
#else
    // Retain auto detection for the original bare-board experiments.
    if (touch_status != ESP_OK) {
        ESP_ERROR_CHECK(i2c_del_master_bus(handle));
        return {false, touch_status, {}};
    }
#endif

    i2c_device_config_t config{};
    config.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    config.device_address = chsc6x;
    config.scl_speed_hz = 100'000;
    ESP_ERROR_CHECK(i2c_master_bus_add_device(handle, &config, &touch));
    ESP_ERROR_CHECK(gpio_set_direction(touch_irq, GPIO_MODE_INPUT));
    ESP_ERROR_CHECK(gpio_set_pull_mode(touch_irq, GPIO_PULLUP_ONLY));
    setup_spi();
    return {true, touch_status, clock_status};
}

bool touched() {
    if (!touch) {
        return false;
    }
    // IRQ can pulse while held. A short quiet interval rearms the tap.
    static std::int64_t until{};
    const auto now = esp_timer_get_time();
    static std::int64_t next_read{};
    if (now >= next_read && gpio_get_level(touch_irq) == 0) {
        std::uint8_t bytes[5]{};
        const auto status = i2c_master_receive(touch, bytes, sizeof(bytes), 25);
        if (status != ESP_OK) {
            next_read = now + 1'000'000;
            std::printf("DISPLAY touch_read=%s\n", esp_err_to_name(status));
        } else if (bytes[0] == 1 && bytes[2] < width && bytes[4] < width) {
            if (now >= until) {
                std::printf("DISPLAY tap x=%u y=%u\n", bytes[2], bytes[4]);
            }
            until = now + 120'000;
        }
    }
    return now < until;
}

#ifdef AIR_TOUCH
namespace test {
namespace {
std::atomic<unsigned> edges{};
static_assert(std::atomic<unsigned>::is_always_lock_free);
void edge(void*) {
    edges.fetch_add(1, std::memory_order_relaxed);
}
}  // namespace

void listen() {
    ESP_ERROR_CHECK(gpio_set_intr_type(touch_irq, GPIO_INTR_NEGEDGE));
    ESP_ERROR_CHECK(gpio_install_isr_service(0));
    ESP_ERROR_CHECK(gpio_isr_handler_add(touch_irq, edge, nullptr));
}

std::optional<Point> poll(Input& input) {
    const unsigned count = edges.load(std::memory_order_relaxed);
    input.low = gpio_get_level(touch_irq) == 0;
    if (!input.low && count == input.edges) {
        return {};
    }
    input.edges = count;
    ++input.reads;
    input.bytes.fill(0);
    input.last_error = i2c_master_receive(touch, input.bytes.data(), input.bytes.size(), 25);
    if (input.last_error != ESP_OK) {
        ++input.errors;
        return {};
    }
    if (input.bytes[0] == 0) {
        return {};
    }
    if (input.bytes[0] != 1 || input.bytes[2] >= width || input.bytes[4] >= width) {
        ++input.invalid;
        return {};
    }
    ++input.reports;
    return Point{input.bytes[2], input.bytes[4]};
}
}  // namespace test

esp_err_t render(const test::Frame& view, std::uint32_t& fingerprint) {
#else
esp_err_t render(const View& view, std::uint32_t& fingerprint) {
#endif
    fingerprint = 2166136261u;
    for (int y = 0; y < width; y += rows) {
        draw(view, y, stripe);
        if (!panel) {
            for (auto pixel : stripe) {
                fingerprint = (fingerprint ^ pixel) * 16777619u;
            }
            continue;
        }
        const auto status = esp_lcd_panel_draw_bitmap(panel, 0, y, width, y + rows, stripe.data());
        if (status != ESP_OK) {
            return status;
        }
        if (ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(250)) != 1) {
            // Do not recycle this buffer after a missing completion.
            return ESP_ERR_TIMEOUT;
        }
    }
    return ESP_OK;
}
}  // namespace air
