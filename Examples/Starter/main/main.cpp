#include <bootloader_random.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_err.h>
#include <esp_flash.h>
#include <esp_heap_caps.h>
#include <esp_random.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace {

void reply(std::string_view command, std::uint64_t boot) {
    if (command != "HELLO" && command != "CHECK") {
        std::puts("COMMANDS HELLO CHECK");
        return;
    }

    std::uint32_t flash{};
    if (const auto status = esp_flash_get_physical_size(nullptr, &flash); status != ESP_OK) {
        std::printf("FAIL step=physical_size status=%d\nEND FAIL\n", status);
        return;
    }
    const auto& app = *esp_app_get_description();
    std::printf("HELLO sdk=%s chip=%s flash=%" PRIu32 " boot=%016" PRIx64 " elf=",
                app.idf_ver, CONFIG_IDF_TARGET, flash, boot);
    for (auto byte : app.app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::putchar('\n');

    if (command == "CHECK") {
        std::uint32_t configured{};
        if (const auto status = esp_flash_get_size(nullptr, &configured); status != ESP_OK) {
            std::printf("FAIL step=configured_size status=%d\nEND FAIL\n", status);
            return;
        }
        constexpr auto caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
        const bool healthy = heap_caps_check_integrity(caps, false);
        std::printf("CHECK configured=%" PRIu32 " heap_ok=%d free=%zu min=%zu largest=%zu stack_left=%u\n",
                    configured, healthy, heap_caps_get_free_size(caps),
                    heap_caps_get_minimum_free_size(caps), heap_caps_get_largest_free_block(caps),
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
        std::puts(healthy && configured == flash ? "END PASS" : "END FAIL");
    }
}

}  // namespace

extern "C" void app_main() {
    // Use the ADC entropy source briefly before any ADC or radio driver starts.
    std::uint64_t boot{};
    bootloader_random_enable();
    esp_fill_random(&boot, sizeof(boot));
    bootloader_random_disable();

    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 1024, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    reply("HELLO", boot);

    std::array<char, 16> line{};
    std::size_t used{};
    while (true) {
        char ch{};
        if (usb_serial_jtag_read_bytes(&ch, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (ch != '\r' && ch != '\n') {
            if (used < line.size()) {
                line[used++] = ch;
            }
        } else if (used) {
            reply({line.data(), used}, boot);
            std::fflush(stdout);
            used = 0;
        }
    }
}
