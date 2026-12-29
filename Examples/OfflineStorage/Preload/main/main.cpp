#include "preload.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>

#if !CONFIG_IDF_TARGET_ESP32C6 || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG || !CONFIG_ESPTOOLPY_FLASHSIZE_4MB
#error "Use the 4 MB XIAO ESP32-C6 with USB Serial/JTAG."
#endif

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::printf("PRELOAD ready elf=");
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::printf(" destination=%016" PRIx64 "\n", preload::destination);
    std::fflush(stdout);

    std::array<char, 26> command{};
    unsigned length{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c == '\n') {
            if (length) {
                break;
            }
            continue;
        }
        if (length == command.size()) {
            std::puts("PRELOAD fault=command count=0");
            return;
        }
        command[length++] = c;
    }

    const auto begin = esp_timer_get_time();
    const auto result = preload::fill({command.data(), length}, [] { vTaskDelay(1); });
    if (!result) {
        std::printf("PRELOAD fault=%s count=%u\n", result.error().reason, result.error().confirmed);
    } else {
        std::printf("PRELOAD complete boot=%016" PRIx64 " count=%" PRIu32 " depth=%" PRIu32 " us=%" PRId64 "\n",
                    result->boot, result->count, result->count, esp_timer_get_time() - begin);
    }
    std::fflush(stdout);
}
