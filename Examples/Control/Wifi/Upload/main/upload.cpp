#include "upload.hpp"
#include "transfer.hpp"

#include <bench_wifi.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <lwip/inet.h>
#include <lwip/sockets.h>

#include <atomic>
#include <cstdio>
#include <type_traits>

namespace upload {
namespace {
using namespace telemetry;

struct Job {
    Reading reading;
    std::uint32_t generation;
};
static_assert(std::is_trivially_copyable_v<Job>);

QueueHandle_t pending;
std::atomic<unsigned> accepted{}, full{}, skipped{};       // Sampler writes.
std::atomic<unsigned> sent{}, failed{}, stale{}, retries{}; // Uploader writes.

void deliver(Job job) {
    const auto ip = bench_wifi_source();
    char address[INET_ADDRSTRLEN];
    if (!inet_ntop(AF_INET, &ip, address, sizeof(address))) {
        ++failed;
        return;
    }
    const auto reading = job.reading;
    for (unsigned attempt = 1; job.generation == bench_wifi_generation(); ++attempt) {
        if (attempt > 1) {
            ++retries;
        }
        Trace trace;
        const auto began = esp_timer_get_time();
        const auto result = put(address, server, reading, trace);
        const auto elapsed = esp_timer_get_time() - began;
        const bool changed = job.generation != bench_wifi_generation();
        const bool again = !changed && !result && retry(result.error(), attempt);
        std::printf("HTTPS seq=%u ppm=%u attempt=%u result=%s status=%d length=%lld header_error=%lld "
                    "tls=%d flags=%d retry=%d us=%lld minimum=%zu stack=%u\n",
                    reading.sequence, reading.value, attempt, label(result), trace.status,
                    static_cast<long long>(trace.length), static_cast<long long>(trace.header_error),
                    trace.tls, trace.flags, again, static_cast<long long>(elapsed),
                    heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
        if (changed) {
            break;  // The old destination may have stored it. Never resend to the new one.
        }
        if (again) {
            vTaskDelay(pdMS_TO_TICKS(250));
            continue;
        }
        if (result) {
            ++sent;
        } else {
            ++failed;
        }
        return;
    }
    ++stale;
    std::printf("HTTPS stale seq=%u\n", reading.sequence);
}

void run(void*) {
    Job job;
    for (;;) {
        if (xQueueReceive(pending, &job, portMAX_DELAY) == pdPASS) {
            deliver(job);
        }
    }
}
}  // namespace

esp_err_t start() {
    pending = xQueueCreate(2, sizeof(Job));
    if (!pending || xTaskCreate(run, "upload", 8192, nullptr, 2, nullptr) != pdPASS) {
        return ESP_ERR_NO_MEM;  // Startup failure is fatal at the caller.
    }
    return ESP_OK;
}

void offer(unsigned sequence, unsigned ppm) {
    const Job job{{sequence, ppm}, bench_wifi_generation()};
    if ((job.generation & 1u) || !bench_wifi_source() || job.generation != bench_wifi_generation()) {
        ++skipped;
    } else if (xQueueSend(pending, &job, 0) == pdPASS) {
        ++accepted;
    } else {
        ++full;
    }
}

// Individual lifetime counts. Compare totals after sampling and delivery drain.
Stats stats() {
    return {accepted, full, skipped, sent, failed, stale, retries};
}
}  // namespace upload
