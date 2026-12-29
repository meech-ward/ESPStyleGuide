#include "transfer.hpp"

#include <bench_wifi.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/inet.h>
#include <lwip/sockets.h>

#include <cstdio>

namespace {
using namespace telemetry;

bool exercise(const char* address, std::uint32_t generation) {
    for (unsigned seq : {1u, 2u, 3u, 4u, 6u, 5u}) {
        const Reading reading{seq, 400 + seq};
        const char* name = seq == 6 ? "different.test" : server;
        for (unsigned attempt = 1; ; ++attempt) {
            if (generation != bench_wifi_generation()) {
                return false;
            }
            Trace trace;
            const auto began = esp_timer_get_time();
            const auto result = put(address, name, reading, trace);
            const auto elapsed = esp_timer_get_time() - began;
            const bool again = !result && retry(result.error(), attempt);
            std::printf("HTTPS seq=%u attempt=%u result=%s status=%d length=%lld header_error=%lld "
                        "tls=%d flags=%d retry=%d us=%lld minimum=%zu stack=%u\n",
                        seq, attempt, label(result), trace.status, static_cast<long long>(trace.length),
                        static_cast<long long>(trace.header_error), trace.tls, trace.flags, again,
                        static_cast<long long>(elapsed),
                        heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
            if (again) {
                vTaskDelay(pdMS_TO_TICKS(250));
                continue;
            }
            Result expected{};
            if (seq == 4) {
                expected = std::unexpected(Failure::size);
            } else if (seq == 6) {
                expected = std::unexpected(Failure::certificate);
            }
            if (result != expected || attempt != (seq == 2 || seq == 3 ? 2u : 1u)) {
                return false;
            }
            break;
        }
    }
    return true;
}
}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(bench_wifi_init_station());
    telemetry::sync_clock();
    ESP_ERROR_CHECK(bench_wifi_join());
    std::puts("HTTPS ready");
    for (;;) {
        const auto generation = bench_wifi_generation();
        const auto ip = bench_wifi_source();
        if (ip && !(generation & 1u) && generation == bench_wifi_generation()) {
            char address[INET_ADDRSTRLEN];
            const bool ok = inet_ntop(AF_INET, &ip, address, sizeof(address)) && exercise(address, generation);
            std::puts(ok ? "HTTPS PASS" : "HTTPS FAIL");
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}
