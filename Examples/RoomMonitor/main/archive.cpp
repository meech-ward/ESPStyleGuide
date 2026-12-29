#include "archive.hpp"
#include "request.hpp"

#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <atomic>

namespace room::archive {
namespace {

constexpr unsigned capacity = 4;
QueueHandle_t pending{};
std::atomic<std::uint32_t> queued{}, sent{}, dropped{}, failed{}, retries{};

#ifdef ROOM_RETRY_TRACE
constexpr bool trace_enabled = true;
#else
constexpr bool trace_enabled = false;
#endif
#ifdef ROOM_RETRY_IF_EMPTY
constexpr bool retry_if_empty = true;
#else
constexpr bool retry_if_empty = false;
#endif

struct Trace {
    const char* first{"retired"};
    std::int64_t first_us{}, backoff_us{}, second_us{};
    unsigned waiting{};
};

[[nodiscard]] Result deliver(const Job& job, Trace& trace) {
    for (unsigned attempt = 0; current(job); ++attempt) {
        if (attempt) {
            ++retries;
        }
        const auto began = trace_enabled ? esp_timer_get_time() : 0;
        const auto result = put(job);
        if constexpr (trace_enabled) {
            const auto elapsed = esp_timer_get_time() - began;
            if (attempt) {
                trace.second_us = elapsed;
            } else {
                trace.first = label(result);
                trace.first_us = elapsed;
            }
        }
        if ((trace_enabled || retry_if_empty) && !attempt) {
            trace.waiting = uxQueueMessagesWaiting(pending);
        }
        if (!current(job)) {
            break;  // Already handed to the old peer? Storage there is unknown.
        }
        if (result || attempt || (result.error() != Failure::transport && result.error() != Failure::busy)) {
            return result;
        }
        // One decision at the first failure. An arrival during the delay
        // does not cancel a retry already chosen.
        if (retry_if_empty && trace.waiting) {
            return result;
        }
        const auto delay = trace_enabled ? esp_timer_get_time() : 0;
        vTaskDelay(pdMS_TO_TICKS(250));
        if constexpr (trace_enabled) {
            trace.backoff_us = esp_timer_get_time() - delay;
        }
    }
    return std::unexpected(Failure::retired);
}

void run(void*) {
    Job job;
    for (;;) {
        if (xQueueReceive(pending, &job, portMAX_DELAY) != pdPASS) {
            continue;
        }
        const auto began = esp_timer_get_time();
        Trace trace;
        const auto result = deliver(job, trace);
        if (result) {
            ++sent;
        } else {
            ++failed;
        }
        --queued;
        std::printf("ARCHIVE seq=%" PRIu32 " result=%s us=%" PRId64 " minimum=%zu stack=%u\n",
                    job.reading.sequence, label(result),
                    esp_timer_get_time() - began,
                    heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
#ifdef ROOM_RETRY_TRACE
        std::printf("RETRY seq=%" PRIu32 " wait_us=%" PRId64 " first_us=%" PRId64
                    " first=%s waiting=%u backoff_us=%" PRId64 " second_us=%" PRId64 " result=%s\n",
                    job.reading.sequence, began - job.offered_us, trace.first_us, trace.first,
                    trace.waiting, trace.backoff_us, trace.second_us, label(result));
#endif
    }
}

}  // namespace

esp_err_t start() {
    if (pending) {
        return ESP_ERR_INVALID_STATE;
    }
    pending = xQueueCreate(capacity, sizeof(Job));
    if (!pending) {
        return ESP_ERR_NO_MEM;
    }
    if (xTaskCreate(run, "archive", 8192, nullptr, 2, nullptr) != pdPASS) {
        vQueueDelete(pending);
        pending = nullptr;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

Offer offer(std::uint64_t boot, const Reading& reading) {
    const auto generation = bench_wifi_generation();
    const Job job{boot, reading, bench_wifi_source(), generation};
    if (!pending) {
        ++dropped;
        return Offer::unavailable;
    }
    if ((generation & 1u) || !current(job)) {
        ++dropped;
        return Offer::changed;
    }
    if (!job.address) {
        ++dropped;
        return Offer::no_source;
    }
    ++queued;  // The worker may finish before the sender resumes.
    if (xQueueSend(pending, &job, 0) != pdPASS) {
        --queued;
        ++dropped;
        return Offer::full;
    }
    return Offer::queued;
}

Stats stats() {
    // Independent counters. Reconcile only after the sampler and worker are idle.
    return {queued, sent, dropped, failed, retries};
}

}  // namespace room::archive
