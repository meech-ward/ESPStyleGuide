#include "../deadline.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_sleep.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cstdio>
#include <string_view>

namespace {
using namespace sampling;
using namespace std::chrono_literals;
using std::chrono::microseconds;

Instant now() {
    return Instant{microseconds{esp_timer_get_time()}};
}

const char* label(Miss error) {
    switch (error) {
        case Miss::too_short: return "short";
        case Miss::still_early: return "early";
        case Miss::sleep_failed: return "failed";
        case Miss::too_late: return "late";
    }
    return "unknown";
}

struct Observation {
    std::array<long long, 2> requested{};
    std::array<long long, 2> returned{};
    const char* state{};
};

Observation observe(microseconds delay, bool delayed, microseconds retry_margin) {
    const auto due = now() + delay;
    Observation record;
    unsigned calls{};
    const auto clock = [&] {
        const auto t = now();
        if (calls) {
            record.returned[calls - 1] = (t - due).count();
        }
        return t;
    };
    const auto sleep = [&](microseconds remaining) {
        if (calls >= record.requested.size()) {
            return false;
        }
        // On the optional second attempt aim inside the allowed window.
        // The due time and the acceptance test never move.
        const auto request = remaining + (calls == 0 ? 0us : retry_margin);
        record.requested[calls++] = request.count();
        if (esp_sleep_enable_timer_wakeup(request.count()) != ESP_OK ||
            esp_light_sleep_start() != ESP_OK ||
            esp_sleep_get_wakeup_causes() != (1U << ESP_SLEEP_WAKEUP_TIMER)) {
            return false;
        }
        if (delayed) {
            vTaskDelay(2);  // Force a scheduling delay before the deadline check.
        }
        return true;
    };
    const auto ready = wait_for_slot(due, clock, sleep);
    record.state = ready ? "ready" : label(ready.error());
    return record;
}

constexpr std::array slots{100ms, 500ms, 1000ms, 100ms};
using Report = std::array<Observation, slots.size()>;

void report(const Report& rows, microseconds retry_margin) {
    std::printf("SLOT begin margin_us=%lld elf=", static_cast<long long>(retry_margin.count()));
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
    for (std::size_t i = 0; i < rows.size(); ++i) {
        const auto& [requests, offsets, state] = rows[i];
        std::printf("SLOT step=%u target_ms=%u delay_ticks=%u first_us=%lld delta_us=%lld "
                    "retry_us=%lld retry_delta_us=%lld result=%s\n",
                    unsigned(i + 1), unsigned(slots[i].count()), i + 1 == slots.size() ? 2U : 0U,
                    requests[0], offsets[0], requests[1], offsets[1], state);
    }
    std::printf("SLOT end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    std::puts("SLOT idle");
    std::fflush(stdout);

    Report rows{};
    bool complete{};
    microseconds retry_margin{};
    std::array<char, 5> line{};
    std::size_t size{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (size < line.size()) {
                line[size++] = c;
            }
            continue;
        }
        const std::string_view command{line.data(), size};
        if (!complete && (command == "RUN" || command == "MID")) {
            retry_margin = command == "MID" ? 1ms : 0ms;
            std::puts("SLOT armed");
            std::fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(750));
            for (std::size_t i = 0; i < slots.size(); ++i) {
                rows[i] = observe(slots[i], i + 1 == slots.size(), retry_margin);
            }
            complete = true;
        } else if (complete && command == "SHOW") {
            report(rows, retry_margin);
        } else if (size) {
            std::puts("SLOT rejected");
        }
        size = 0;
        std::fflush(stdout);
    }
}
