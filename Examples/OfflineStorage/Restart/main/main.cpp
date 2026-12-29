#include "trial.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <charconv>
#include <cinttypes>
#include <cstdio>
#include <string_view>

#if !CONFIG_IDF_TARGET_ESP32C6 || !CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG || !CONFIG_ESPTOOLPY_FLASHSIZE_4MB
#error "Use the 4 MB XIAO ESP32-C6 with USB Serial/JTAG."
#endif

namespace {

using namespace trial;

std::string_view command(std::array<char, 24>& input) {
    std::fflush(stdout);
    unsigned size{};
    while (size < input.size()) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c == '\n') {
            if (!size) {
                continue;
            }
            return {input.data(), size};
        }
        input[size++] = c;
    }
    return {};
}

Status run() {
    const auto* part = outbox();
    if (!part) {
        return std::unexpected(Fault::layout);
    }
    offline::FlashRing ring;
    std::array<char, 24> input{};
    auto request = command(input);
    unsigned serial = sectors;
    if (request == "PRIME") {
        if (auto result = prime(ring, *part, [] { vTaskDelay(1); }); !result) {
            return result;
        }
        std::printf("CUT primed serial=%u depth=%u repair_bytes=4\n", serial, unsigned(ring.size()));
    } else if (request.starts_with("CHECK ")) {
        request.remove_prefix(6);
        const auto end = request.data() + request.size();
        const auto parsed = std::from_chars(request.data(), end, serial);
        if (parsed.ec != std::errc{} || parsed.ptr != end || serial < sectors || serial > 1000) {
            return std::unexpected(Fault::state);
        }
        const auto phase = observe(*part, serial);
        if (!phase) {
            return std::unexpected(phase.error());
        }
        const auto start = esp_timer_get_time();
        if (!ring.open()) {
            return std::unexpected(Fault::open);
        }
        const auto elapsed = esp_timer_get_time() - start;
        const auto depth = unsigned(ring.size());
        const auto repaired = ring.metrics().programmed_bytes;
        if (auto result = verify(ring, serial, *phase); !result) {
            return result;
        }
        std::printf("CUT checked serial=%u state=%s depth=%u verified=%u repair_bytes=%" PRIu64
                    " open_us=%" PRId64 "\n", serial, name(*phase), depth, depth, repaired, elapsed);
        const auto action = command(input);
        if (action == "STOP") {
            std::printf("CUT done depth=%u\n", unsigned(ring.size()));
            return {};
        }
        if (action != "NEXT") {
            return std::unexpected(Fault::state);
        }
        const auto next = arm(ring, *part, serial, *phase);
        if (!next) {
            return std::unexpected(next.error());
        }
        serial = *next;
        std::printf("CUT armed serial=%u depth=%u\n", serial, unsigned(ring.size()));
    } else {
        return std::unexpected(Fault::state);
    }
    if (command(input) != "GO") {
        return std::unexpected(Fault::state);
    }
    // The host resets at a chosen delay. A completed append can still
    // be waiting here when the reset lands.
    if (!ring.append(sample(serial, slots + 1))) {
        return std::unexpected(Fault::append);
    }
    return {};
}

}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::printf("CUT ready elf=");
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
    if (auto result = run(); !result) {
        std::printf("CUT fault=%u\n", unsigned(result.error()));
    }
    std::fflush(stdout);
}
