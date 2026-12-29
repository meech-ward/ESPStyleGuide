#include "panel.hpp"

#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <array>
#include <cinttypes>
#include <cstdio>

namespace {
using namespace air;

// Fixed examples for checking the LCD before fitting any sensor or joining Wi-Fi.
constexpr Sample sample{1, 1, 812, 21'700, 45'800};

[[nodiscard]] std::int64_t paint(Page page) {
    const auto start = esp_timer_get_time();
    std::uint32_t unused{};
    const auto status = render({page, State::live, sample, 0}, unused);
    if (status != ESP_OK) {
        std::printf("DISPLAY halted error=%s\n", esp_err_to_name(status));
        // Do not return ownership of the stripe on an uncertain DMA completion.
        vTaskSuspend(nullptr);
    }
    return esp_timer_get_time() - start;
}
}  // namespace

extern "C" void app_main() {
    using namespace air;
    const auto panel = start_panel();
    std::array<std::int64_t, 3> timings{};
    for (auto page : {Page::temperature, Page::humidity, Page::co2}) {
        timings[static_cast<unsigned>(page)] = paint(page);
        vTaskDelay(pdMS_TO_TICKS(600));
    }
    Dial dial;
    unsigned taps{};
    std::int64_t next{};
    while (true) {
        if (dial.touch(touched())) {
            ++taps;
            const auto elapsed = paint(dial.page);
            std::printf("DEMO tap=%u page=%d draw_us=%" PRId64 "\n",
                        taps, static_cast<int>(dial.page), elapsed);
            next = 0;
        }
        const auto now = esp_timer_get_time();
        if (now >= next) {
            std::printf("DEMO touch=%s rtc=%s co2_us=%" PRId64 " temp_us=%" PRId64
                        " rh_us=%" PRId64 " taps=%u page=%d elf=",
                        esp_err_to_name(panel.touch_probe),
                        panel.clock_probe ? esp_err_to_name(*panel.clock_probe) : "unchecked",
                        timings[0], timings[1], timings[2], taps, static_cast<int>(dial.page));
            for (auto byte : esp_app_get_description()->app_elf_sha256) {
                std::printf("%02x", static_cast<unsigned>(byte));
            }
            std::putchar('\n');
            std::fflush(stdout);
            next = now + 2'000'000;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
