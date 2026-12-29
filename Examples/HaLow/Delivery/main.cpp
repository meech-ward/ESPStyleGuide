#include "exchange.hpp"
#include "radio.h"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_netif.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <nvs_flash.h>

#include <array>
#include <charconv>
#include <cstdio>
#include <cstring>
#include <string_view>

namespace {
#ifdef CONFIG_HALOW_AP_MODE
constexpr auto role = "ap";
#else
constexpr auto role = "station";
#endif

void identity(const char* event) {
    std::printf("%s role=%s elf=", event, role);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", byte);
    }
    std::puts("");
}

// SEED and OPEN precede JOIN. Only the USB test fixture can select a fault.
esp_err_t run() {
    std::array<char, 104> line{};
    std::size_t used{};
    bool invalid{}, prepared{}, faults{};
    auto next = esp_timer_get_time();
    for (;;) {
        if (!prepared && esp_timer_get_time() >= next) {
            identity("WIFI READY");
            next = esp_timer_get_time() + 1'000'000;
        }
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, pdMS_TO_TICKS(100)) != 1) {
            continue;
        }
        if (c != '\n') {
            if (used == line.size() - 1 || c == '\r' || !c) {
                invalid = true;
            } else {
                line[used++] = c;
            }
            continue;
        }

        const std::string_view input{line.data(), used};
        if (!invalid && !prepared && (input.starts_with("SEED ") || input.starts_with("OPEN "))) {
            std::uint32_t run_id{};
            const auto end = input.data() + input.size();
            const auto parsed = std::from_chars(input.data() + 5, end, run_id);
            const std::string_view mode{parsed.ptr, end};
            if (parsed.ec != std::errc{} || !run_id || (mode != " faults" && mode != " clean")) {
                return ESP_ERR_INVALID_ARG;
            }
            faults = mode == " faults";
            if (auto err = telemetry::prepare(run_id, input.starts_with("SEED ")); err != ESP_OK) {
                return err;
            }
            prepared = true;
        } else if (!invalid && prepared && input.starts_with("JOIN ")) {
            const auto tab = input.find('\t');
            if (tab != input.npos) {
                line[tab] = '\0';
                const auto status = radio_enable(line.data() + 5, line.data() + tab + 1);
                explicit_bzero(line.data(), line.size());
                if (status != 0) {
                    return ESP_FAIL;
                }
                const auto result = telemetry::exchange(faults);
                std::printf("LINK resources stack=%u free=%zu minimum=%zu\n",
                            static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
                            heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                            heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
                return result;
            }
        }
        explicit_bzero(line.data(), line.size());
        used = 0;
        invalid = false;
    }
}
}  // namespace

extern "C" void app_main() {
    identity("LINK boot");
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_netif_init());
    if (auto err = radio_boot(); err != ESP_OK) {
        std::printf("LINK stopped boot=%d\n", err);
        return;
    }
    usb_serial_jtag_driver_config_t console{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&console));
    usb_serial_jtag_vfs_use_driver();
    if (auto err = run(); err != ESP_OK) {
        std::printf("LINK stopped delivery=%d\n", err);
    }
}
