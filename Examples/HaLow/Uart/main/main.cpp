#include "exchange.hpp"

#include <driver/uart.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <array>
#include <cstdio>
#include <string_view>

namespace {
constexpr auto radio = UART_NUM_1;
constexpr int rx_pin = 4;
constexpr int tx_pin = 5;

std::string_view wait_for_host(std::array<char, 48>& line) {
    std::size_t used{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (used < line.size()) {
                line[used++] = c;
            }
            continue;
        }
        const std::string_view command{line.data(), used};
        if (command == "RELAY" || command.starts_with("PING ") || command.starts_with("ECHO ") ||
            command.starts_with("DROP ")) {
            return command;
        }
        if (command == "HELLO") {
            std::printf("UART READY rx=%d tx=%d baud=115200 elf=", rx_pin, tx_pin);
            for (auto byte : esp_app_get_description()->app_elf_sha256) {
                std::printf("%02x", static_cast<unsigned>(byte));
            }
            std::puts("");
            std::fflush(stdout);
        }
        used = 0;
    }
}

// Only this task touches either stream. A truncated command or a lost byte
// invalidates the session. Do not replay a partially forwarded AT command.
esp_err_t relay(QueueHandle_t events) {
    constexpr auto wait = pdMS_TO_TICKS(100);
    std::array<unsigned char, 256> bytes{};
    for (;;) {
        uart_event_t event{};
        while (xQueueReceive(events, &event, 0) == pdTRUE) {
            if (event.type != UART_DATA) {
                return ESP_FAIL;
            }
        }
        const int received = uart_read_bytes(radio, bytes.data(), bytes.size(), 0);
        if (received < 0 || (received && usb_serial_jtag_write_bytes(bytes.data(), received, wait) != received)) {
            return ESP_FAIL;
        }
        const int sent = usb_serial_jtag_read_bytes(bytes.data(), bytes.size(), received ? 0 : 1);
        if (sent < 0 || (sent && uart_write_bytes(radio, bytes.data(), sent) != sent)) {
            return ESP_FAIL;
        }
    }
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t usb{.tx_buffer_size = 4096, .rx_buffer_size = 2048};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
    std::array<char, 48> line{};
    const auto command = wait_for_host(line);

    uart_config_t config{};
    config.baud_rate = 115200;
    config.data_bits = UART_DATA_8_BITS;
    config.stop_bits = UART_STOP_BITS_1;
    config.parity = UART_PARITY_DISABLE;
    config.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    config.source_clk = UART_SCLK_DEFAULT;
    QueueHandle_t events{};
    ESP_ERROR_CHECK(uart_driver_install(radio, 4096, 0, 32, &events, 0));
    ESP_ERROR_CHECK(uart_param_config(radio, &config));
    ESP_ERROR_CHECK(uart_set_pin(radio, tx_pin, rx_pin, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    if (command != "RELAY") {
        const auto status = wnb::exchange(events, command);
        const auto stack = static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr));
        const auto free = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        std::printf("WIRE end error=%d stack=%u min_free=%zu\n", status, stack, free);
        std::fflush(stdout);
        return;
    }
    std::puts("UART RELAY");
    std::fflush(stdout);
    if (relay(events) != ESP_OK) {
        std::puts("UART STOP");
    }
}
