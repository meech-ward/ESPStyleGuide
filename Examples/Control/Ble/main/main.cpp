#include "role.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <nvs_flash.h>

#include <array>
#include <cstdio>

namespace {
TaskHandle_t application;
TaskHandle_t host;

void run_host(void*) {
    host = xTaskGetCurrentTaskHandle();
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void on_sync() {
    xTaskNotifyGive(application);
}

void console() {
    std::array<char, 32> line{};
    std::size_t used{};
    while (true) {
        char ch{};
        if (usb_serial_jtag_read_bytes(&ch, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (ch != '\n' && ch != '\r') {
            if (used < line.size()) {
                line[used++] = ch;
            }
            continue;
        }
        if (used > 0) {
            bench::command({line.data(), used});
            std::fflush(stdout);
            used = 0;
        }
    }
}
}  // namespace

void bench::report(const char* role, const char* identity) {
    constexpr auto caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    const auto* app = esp_app_get_description();
    std::printf("BLE role=%s id=%s sdk=%s elf=", role, identity, app->idf_ver);
    for (auto byte : app->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::printf(" free=%zu min=%zu largest=%zu app_stack_left=%u host_stack_left=%u\n",
                heap_caps_get_free_size(caps), heap_caps_get_minimum_free_size(caps),
                heap_caps_get_largest_free_block(caps),
                static_cast<unsigned>(uxTaskGetStackHighWaterMark(application)),
                static_cast<unsigned>(uxTaskGetStackHighWaterMark(host)));
}

extern "C" void app_main() {
    application = xTaskGetCurrentTaskHandle();
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(nimble_port_init());
    bench::initialize_role();
    ble_hs_cfg.sync_cb = on_sync;
    nimble_port_freertos_init(run_host);
    ESP_ERROR_CHECK(ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(5000)) ? ESP_OK : ESP_ERR_TIMEOUT);
    std::uint8_t address_type{};
    ESP_ERROR_CHECK(ble_hs_util_ensure_addr(0));
    ESP_ERROR_CHECK(ble_hs_id_infer_auto(0, &address_type));
    bench::start_role(address_type);
    bench::command("HELLO");
    std::fflush(stdout);
    console();
}
