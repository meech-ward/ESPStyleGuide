#include "plan.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_attr.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sys/time.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>

namespace {
using namespace wake;
constexpr std::uint32_t timer = 1U << ESP_SLEEP_WAKEUP_TIMER;

struct Sample {
    std::int64_t elapsed_us;
    std::int64_t uptime_us;
    std::uint32_t causes;
};

struct Report {
    Pending pending;
    std::int64_t departure_us;
    std::array<unsigned, light_us.size()> schedule;
    std::array<Sample, light_us.size()> light;
    std::array<Sample, deep_us.size()> deep;
};

RTC_DATA_ATTR constinit Report kept{};

enum class State { idle, complete, invalid, wrong_cause, clock_error, sleep_error };
State state = State::idle;
esp_err_t sleep_error = ESP_OK;

std::int64_t system_us() {
    timeval now{};
    if (gettimeofday(&now, nullptr) != 0) {
        return -1;
    }
    return now.tv_sec * 1'000'000LL + now.tv_usec;
}

void sleep_until_boot(std::uint32_t index, bool damage) {
    sleep_error = esp_sleep_enable_timer_wakeup(deep_us[index]);
    if (sleep_error == ESP_OK) {
        kept.pending = arm(kept.pending.run, index);
        if (damage) {
            kept.pending.guard ^= 1;
        }
        kept.departure_us = system_us();
        if (kept.departure_us < 0) {
            state = State::clock_error;
            return;
        }
        sleep_error = esp_deep_sleep_try_to_start();  // Returns only on failure.
    }
    kept.pending.index = deep_us.size();
    state = State::sleep_error;
}

void resume() {
    const auto arrival = system_us();
    const auto uptime = esp_timer_get_time();
    const auto pending = kept.pending;
    kept.pending.index = deep_us.size();  // Consume before considering any further sleep.
    if (!pending.valid()) {
        state = State::invalid;
        return;
    }
    const auto causes = esp_sleep_get_wakeup_causes();
    if (causes != timer) {
        state = State::wrong_cause;
        return;
    }
    if (arrival <= kept.departure_us || kept.departure_us < 0) {
        state = State::clock_error;
        return;
    }
    kept.deep[pending.index] = {arrival - kept.departure_us, uptime, causes};
    if (pending.index + 1 < deep_us.size()) {
        sleep_until_boot(pending.index + 1, false);
        return;
    }
    state = State::complete;
}

void start(Request request) {
    kept = {};
    kept.pending.run = request.id;
    kept.schedule = light_us;
    if (request.reverse) {
        std::ranges::reverse(kept.schedule);
    }
    if (!request.damage) {
        for (std::size_t i = 0; i < light_us.size(); ++i) {
            sleep_error = esp_sleep_enable_timer_wakeup(kept.schedule[i]);
            if (sleep_error != ESP_OK) {
                state = State::sleep_error;
                return;
            }
            const auto before = esp_timer_get_time();
            sleep_error = esp_light_sleep_start();
            const auto after = esp_timer_get_time();
            if (sleep_error != ESP_OK) {
                state = State::sleep_error;
                return;
            }
            const auto causes = esp_sleep_get_wakeup_causes();
            if (causes != timer) {
                state = State::wrong_cause;
                return;
            }
            kept.light[i] = {after - before, after, causes};
        }
    }
    sleep_until_boot(0, request.damage);
}

void identity() {
    std::printf("WAKE image chip=%s elf=", CONFIG_IDF_TARGET);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
}

void report() {
    identity();
    switch (state) {
        case State::idle: std::puts("WAKE idle"); return;
        case State::invalid:
            std::printf("WAKE stopped reason=invalid-record observed=%08" PRIx32 " reset=deep\n",
                        kept.pending.run);
            return;
        case State::wrong_cause: std::puts("WAKE stopped reason=wrong-cause"); return;
        case State::clock_error: std::puts("WAKE stopped reason=clock"); return;
        case State::sleep_error:
            std::printf("WAKE stopped reason=sleep sdk=%d\n", sleep_error);
            return;
        case State::complete: break;
    }
    std::printf("WAKE recovered run=%08" PRIx32 " reset=deep timer_bit=%" PRIu32 "\n",
                kept.pending.run, timer);
    const auto rows = [](const char* mode, const auto& schedule, const auto& samples) {
        for (std::size_t i = 0; i < schedule.size(); ++i) {
            const auto& sample = samples[i];
            std::printf("WAKE %s step=%u request_us=%u elapsed_us=%" PRId64
                        " uptime_us=%" PRId64 " causes=%" PRIu32 "\n",
                        mode, unsigned(i + 1), schedule[i], sample.elapsed_us, sample.uptime_us, sample.causes);
        }
    };
    rows("light", kept.schedule, kept.light);
    rows("deep", deep_us, kept.deep);
    std::printf("WAKE end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}

void console() {
    std::array<char, 24> line{};
    std::size_t size{};
    bool bad{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (c < ' ' || c > '~' || size == line.size()) {
                bad = true;
            } else {
                line[size++] = c;
            }
            continue;
        }
        const std::string_view input{line.data(), size};
        if (!bad && input == "SHOW") {
            report();
        } else if (const auto parsed = parse(input); !bad && state == State::idle && parsed) {
            const auto request = *parsed;
            std::printf("WAKE armed %.*s\n", int(size), input.data());
            std::fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(750));
            start(request);
            report();  // A successful handoff never returns.
        } else if (bad || size) {
            std::puts("WAKE rejected");
        }
        std::fflush(stdout);
        size = 0;
        bad = false;
    }
}
}  // namespace

extern "C" void app_main() {
    if (esp_reset_reason() == ESP_RST_DEEPSLEEP) {
        resume();
    } else {
        kept = {};
    }
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    // The host may still be opening a new USB device. Leave the retained
    // report untouched until a reader explicitly asks for it with SHOW.
    if (state == State::idle) {
        report();
    }
    console();
}
