#include "central.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <host/ble_hs.h>
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <nvs_flash.h>

#include <array>
#include <cstdio>

#if !CONFIG_IDF_TARGET_ESP32S3 || !CONFIG_ESPTOOLPY_FLASHSIZE_8MB || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#error "Use the 8 MB XIAO ESP32-S3 Sense with USB Serial/JTAG."
#endif

namespace {
TaskHandle_t console_task;

void console() {
    std::array<char, 48> line{};
    std::size_t used{};
    bool overflow{};
    while (true) {
        peer::tick();
        char ch{};
        if (usb_serial_jtag_read_bytes(&ch, 1, pdMS_TO_TICKS(100)) != 1) {
            continue;
        }
        if (ch != '\n' && ch != '\r') {
            if (used < line.size()) {
                line[used++] = ch;
            } else {
                overflow = true;
            }
            continue;
        }
        if (used) {
            const bool success = !overflow && peer::command({line.data(), used});
            std::puts(success ? "END PASS" : "END FAIL");
            std::fflush(stdout);
            used = 0;
            overflow = false;
        }
    }
}
}  // namespace

void peer::identify(const char* target, bool linked) {
    const auto* app = esp_app_get_description();
    std::printf("ID profile=sense elf_sha256=");
    for (const auto byte : app->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::printf(" reset=%d target=%s linked=%d sdk=%s\n",
                int(esp_reset_reason()), target, int(linked), app->idf_ver);
}

extern "C" void app_main() {
    console_task = xTaskGetCurrentTaskHandle();
    usb_serial_jtag_driver_config_t usb{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(nimble_port_init());
    peer::initialize();
    ble_hs_cfg.sync_cb = [] { xTaskNotifyGive(console_task); };
    nimble_port_freertos_init([](void*) {
        nimble_port_run();
        nimble_port_freertos_deinit();
    });
    ESP_ERROR_CHECK(ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(5000)) ? ESP_OK : ESP_ERR_TIMEOUT);
    std::uint8_t address_type{};
    ESP_ERROR_CHECK(ble_hs_util_ensure_addr(0));
    ESP_ERROR_CHECK(ble_hs_id_infer_auto(0, &address_type));
    peer::start(address_type);
    peer::identify("RoomAir", false);
    std::fflush(stdout);
    console();
}
