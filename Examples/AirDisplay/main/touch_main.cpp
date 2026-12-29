#include "touch_panel.hpp"

#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cinttypes>
#include <cstdio>

extern "C" void app_main() {
    using namespace air;
    const auto panel = start_panel();
    test::listen();
    test::Test session;
    test::Input input;
    std::optional<test::Frame> drawn;
    std::uint64_t next{};
    std::uint64_t last{};
    unsigned contacts{};
    std::int64_t elapsed{};
    while (true) {
        const auto point = test::poll(input);
        const auto now = static_cast<std::uint64_t>(esp_timer_get_time() / 1000);
        const auto before = session.frame();
        session.update(point, now);
        const auto view = session.frame();
        const bool first = point && (!contacts || now - last >= test::release_ms);
        if (first) {
            ++contacts;
        }
        if (point) {
            last = now;
        }
        if (first || before.step != view.step || before.retry != view.retry) {
            std::printf("TOUCH event=%u ms=%" PRIu64 " from=%d to=%d x=%d y=%d retry=%d mask=%02x\n",
                        contacts, now, static_cast<int>(before.step), static_cast<int>(view.step),
                        point ? point->x : -1, point ? point->y : -1, view.retry, session.candidates());
            next = 0;
        }
        if (!drawn || *drawn != view) {
            const auto start = esp_timer_get_time();
            std::uint32_t unused{};
            const auto status = render(view, unused);
            if (status != ESP_OK) {
                std::printf("TOUCH halted error=%s\n", esp_err_to_name(status));
                vTaskSuspend(nullptr);
            }
            elapsed = esp_timer_get_time() - start;
            drawn = view;
        }
        if (now >= next) {
            const auto& b = input.bytes;
            std::printf("TOUCH step=%d ms=%" PRIu64 " edges=%u low=%d reads=%u points=%u errors=%u "
                        "invalid=%u raw=%02x%02x%02x%02x%02x last=%s probe=%s rtc=%s contacts=%u "
                        "misses=%u mask=%02x rgb=%d draw_us=%" PRId64 " stack=%u hits=",
                        static_cast<int>(view.step), now, input.edges, input.low, input.reads,
                        input.reports, input.errors, input.invalid, b[0], b[1], b[2], b[3], b[4],
                        esp_err_to_name(input.last_error), esp_err_to_name(panel.touch_probe),
                        esp_err_to_name(panel.clock_probe.value_or(ESP_FAIL)), contacts, session.misses(),
                        session.candidates(), view.step == test::Step::done ? int(view.colors_ok) : -1,
                        elapsed, static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
            for (auto hit : session.hits()) {
                std::printf("%02x%02x", hit.x, hit.y);
            }
            std::printf(" elf=");
            for (auto byte : esp_app_get_description()->app_elf_sha256) {
                std::printf("%02x", static_cast<unsigned>(byte));
            }
            std::putchar('\n');
            std::fflush(stdout);
            next = now + 2500;
        }
        vTaskDelay(1);
    }
}
