#include "archive.hpp"
#include "model.hpp"

#include <esp_event.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cstdio>
#include <cstdlib>

extern "C" void app_main() {
    namespace archive = room::archive;
    ESP_ERROR_CHECK(esp_event_loop_create_default());  // Normally created by bench_wifi.
    ESP_ERROR_CHECK(archive::start());
    const auto submit = [](room::Reading reading) {
        if (archive::offer(0xfedcba9876543210ull, reading) != archive::Offer::queued) {
            std::_Exit(1);
        }
    };
    submit({1, 5000, 850, -1234, 65000});
    if (std::getenv("ROOM_SERIES")) {
        submit({1, 5000, 850, -1234, 65000}); // duplicate
        submit({1, 5000, 851, -1234, 65000}); // conflict
        submit({UINT32_MAX, INT64_MAX, 65535, 130000, 100000});
    }
    for (int i = 0; i < 1000; ++i) {
        vTaskDelay(pdMS_TO_TICKS(20));
        const auto stats = archive::stats();
        if (!stats.queued) {
            std::printf("RESULT sent=%u dropped=%u failed=%u retries=%u\n",
                        stats.sent, stats.dropped, stats.failed, stats.retries);
            std::fflush(stdout);
            std::_Exit(0);
        }
    }
    std::_Exit(1);
}
