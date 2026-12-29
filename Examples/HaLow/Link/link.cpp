#if defined(HALOW_BENCH_MEDIA)
#include "media.hpp"
#elif defined(HALOW_BENCH_TCP)
#include "stream.hpp"
#else
#include "probe.hpp"
#endif
#include "radio.h"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_netif.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <nvs_flash.h>

#include <array>
#include <cstdio>
#include <cstring>
#include <string_view>

namespace {
#ifdef CONFIG_HALOW_AP_MODE
constexpr auto role = "ap";
#else
constexpr auto role = "station";
#endif

// Match Examples/Bench/bench.py join. Keep credentials out of the firmware,
// flash and output. Discard an oversized line in full.
int provision() {
    std::array<char, 104> line{};
    std::size_t used{};
    bool invalid{};
    auto next = esp_timer_get_time();
    for (;;) {
        if (esp_timer_get_time() >= next) {
            std::printf("WIFI READY role=%s elf=", role);
            for (auto byte : esp_app_get_description()->app_elf_sha256) {
                std::printf("%02x", byte);
            }
            std::puts("");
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
        const auto tab = input.find('\t');
        if (!invalid && input.starts_with("JOIN ") && tab != input.npos) {
            line[tab] = '\0';
            const auto status = radio_enable(line.data() + 5, line.data() + tab + 1);
            explicit_bzero(line.data(), line.size());
            return status;
        }
        explicit_bzero(line.data(), line.size());
        used = 0;
        invalid = false;
    }
}

#ifndef HALOW_BENCH_MEDIA
void run() {
    bool connected{};
    bool first = true;
    for (;;) {
        const bool up = radio_ready();
        if (up != connected) {
            connected = up;
            std::printf("LINK up=%d ms=%lld\n", up, static_cast<long long>(esp_timer_get_time() / 1000));
        }
        if (!up) {
            vTaskDelay(pdMS_TO_TICKS(250));
            continue;
        }
        if (first) {
            std::printf("WIFI ip=%s\n", radio_address());
            first = false;
        }
#ifdef HALOW_BENCH_TCP
#ifdef CONFIG_HALOW_AP_MODE
        const auto result = stream::receive(radio_address());
#else
        const auto result = stream::send(BENCH_AP_ADDRESS, esp_random());
#endif
        std::printf("LINK tcp=%d stack=%u free=%zu\n", result.error,
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
                    heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
#ifdef CONFIG_HALOW_AP_MODE
        vTaskDelay(pdMS_TO_TICKS(result.error ? 250 : 1));
        continue;
#endif
#elif defined(CONFIG_HALOW_AP_MODE)
        if (const int error = probe::serve()) {
            std::printf("LINK serve_error=%d\n", error);
        }
#else
        const auto result = probe::measure(BENCH_AP_ADDRESS, esp_random());
        std::printf("LINK matched=%u stack=%u free=%zu\n", result.matched,
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
                    heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
#endif
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}
#endif
}  // namespace

extern "C" void app_main() {
    std::printf("LINK boot role=%s elf=", role);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", byte);
    }
    std::puts("");
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_netif_init());
    if (const auto status = radio_boot(); status != ESP_OK) {
        // The vendor port has no rollback after a failed boot. Do not re-enter.
        std::printf("LINK stopped boot=%d provisioned=0\n", status);
        return;
    }
    usb_serial_jtag_driver_config_t console{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&console));
    usb_serial_jtag_vfs_use_driver();
    if (const auto status = provision(); status != 0) {
        std::printf("LINK stopped enable=%d\n", status);
        return;
    }
#ifdef HALOW_BENCH_MEDIA
    media::run();
#else
    run();
#endif
}
