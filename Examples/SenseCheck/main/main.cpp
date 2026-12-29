#include "sense_check.hpp"

#include <driver/gpio.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_flash.h>
#include <esp_heap_caps.h>
#include <esp_psram.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace {

void identify() {
    std::uint32_t flash{};
    ESP_ERROR_CHECK(esp_flash_get_physical_size(nullptr, &flash));
    std::printf("SENSE sdk=%s chip=%s flash=%" PRIu32 " psram=%zu elf=",
                esp_get_idf_version(), CONFIG_IDF_TARGET, flash, esp_psram_get_size());
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::putchar('\n');
}

void process(std::string_view command) {
    if (command == "HELLO") {
        identify();
        return;
    }
    const bool camera = command == "CAMERA" || command == "CHECK";
    const bool mic = command == "MIC" || command == "CHECK";
    if (!camera && !mic) {
        std::puts("COMMANDS HELLO CAMERA MIC CHECK");
        return;
    }

    // A missing sensor should still leave the other diagnostic usable.
    bool passed = true;
    if (camera) {
        const auto status = check_camera();
        std::printf("CAMERA status=%s\n", esp_err_to_name(status));
        passed = status == ESP_OK;
    }
    if (mic) {
        const auto status = check_microphone();
        std::printf("MIC status=%s\n", esp_err_to_name(status));
        passed = passed && status == ESP_OK;
    }
    std::printf("MEM internal_free=%zu internal_min=%zu stack_left=%u\n",
                heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    std::puts(passed ? "END PASS" : "END FAIL");
}
}  // namespace

extern "C" void app_main() {
    // The active-low user LED shares GPIO21 with SD chip select on some revisions.
    // Run this diagnostic with the slot empty.
    constexpr auto led = GPIO_NUM_21;
    bool led_on = false;
    ESP_ERROR_CHECK(gpio_set_level(led, 1));
    ESP_ERROR_CHECK(gpio_set_direction(led, GPIO_MODE_OUTPUT));
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::puts("Sense ready. Send HELLO, CAMERA, MIC or CHECK.");
    std::array<char, 16> line{};
    std::size_t used{};
    while (true) {
        char ch{};
        // Use the existing idle wait. Sensor measurements run without a blinker task.
        if (usb_serial_jtag_read_bytes(&ch, 1, pdMS_TO_TICKS(500)) == 0) {
            led_on = !led_on;
            ESP_ERROR_CHECK(gpio_set_level(led, led_on ? 0 : 1));
            continue;
        }
        if (ch == '\r' || ch == '\n') {
            if (used) {
                process({line.data(), used});
                std::fflush(stdout);
            }
            used = 0;
        } else if (used < line.size()) {
            line[used++] = ch;
        }
    }
}
