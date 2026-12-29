#include "archive.hpp"
#include "flash_ring.hpp"
#include "request.hpp"

#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <algorithm>
#include <atomic>
#include <type_traits>

namespace room::archive {
namespace {

using offline::Sample;
constexpr std::uint64_t destination = ROOM_DESTINATION;
static_assert(destination);

enum class Kind { reading, receipt };
struct Event {
    Kind kind;
    Sample sample;
};
static_assert(std::is_trivially_copyable_v<Event>);
static_assert(std::is_trivially_copyable_v<Sample>);

offline::FlashRing outbox;
QueueHandle_t inbox{}, outgoing{};
std::atomic<bool> available{};
std::atomic<std::uint32_t> queued{}, sent{}, failed{}, retries{};
std::atomic<unsigned> inbox_full{}, flash_full{}, unavailable{};
// Only the storage owner can latch a fault. A late network completion
// must never clear that fault. Poll these independently like the counters.
std::atomic<const char*> store_issue{"unavailable"}, upload_state{"ready"};

unsigned stack() {
    return unsigned(uxTaskGetStackHighWaterMark(nullptr));
}

void fault(offline::Error reason, const char* issue = "storage") {
    store_issue = issue;
    available = false;
    ++failed;
    std::printf("STORE error=%d\n", int(reason));
}

// One task changes flash. One other task holds a copy of the head until
// a matching receipt arrives. The sampler waits for neither task.
void store_task(void*) {
    bool sending = false;
    while (available) {
        if (!sending && outbox.size()) {
            const auto first = outbox.oldest();
            if (!first || !*first) {
                fault(first ? offline::Error::invalid : first.error());
                break;
            }
            if ((*first)->destination != destination) {
                fault(offline::Error::invalid, "destination");
                break;
            }
            if (xQueueSend(outgoing, &**first, 0) != pdPASS) {
                fault(offline::Error::unavailable);
                break;
            }
            sending = true;
        }
        Event event{};
        if (xQueueReceive(inbox, &event, portMAX_DELAY) != pdPASS) {
            continue;
        }
        const auto& r = event.sample;
#ifdef ROOM_APPEND_TRACE
        const auto erases = outbox.metrics().erases;
#endif
        const auto begin = esp_timer_get_time();
        const bool receipt = event.kind == Kind::receipt;
        const auto result = receipt ? outbox.acknowledge(r.id()) : outbox.append(r);
        if (!result) {
            if (!receipt && result.error() == offline::Error::full) {
                ++flash_full;
                --queued;
                std::printf("STORE rejected boot=%016" PRIx64 " seq=%" PRIu32 " reason=full\n",
                            r.boot, r.sequence);
                continue;
            }
            fault(result.error());  // Ambiguous write. Recover from flash on restart.
            break;
        }
        if (receipt) {
            --queued;
            ++sent;
            sending = false;
        }
        const auto end = esp_timer_get_time();
        std::printf("STORE %s boot=%016" PRIx64 " seq=%" PRIu32 " depth=%u us=%" PRId64 " stack=%u\n",
                    receipt ? "released" : "saved", r.boot, r.sequence, unsigned(outbox.size()),
                    end - begin, stack());
#ifdef ROOM_APPEND_TRACE
        if (!receipt) {
            std::printf("APPEND seq=%" PRIu32 " begin_us=%" PRId64 " end_us=%" PRId64 " erases=%" PRIu64 "\n",
                        r.sequence, begin, end, outbox.metrics().erases - erases);
        }
#endif
    }
    vTaskDelete(nullptr);
}

// A receiver can be repaired without a route change. Probe once a minute
// with the same checks, or sooner if the selected route changes.
void wait_for_repair(const Job& job) {
    constexpr unsigned poll_ms = 500;
    const auto begin = esp_timer_get_time();
    for (unsigned ms = 0; ms < 60'000; ms += poll_ms) {
        if (!available || !current(job)) {
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(poll_ms));
    }
    if (available && current(job)) {
        std::printf("RETRY boot=%016" PRIx64 " seq=%" PRIu32 " waited_us=%" PRId64 "\n",
                    job.boot, job.reading.sequence, esp_timer_get_time() - begin);
    }
}

void upload_task(void*) {
    Sample r{};
    while (xQueueReceive(outgoing, &r, portMAX_DELAY) == pdPASS) {
        std::uint32_t delay_ms = 500;
        bool repeated = false;
        while (available) {
            const auto version = bench_wifi_generation();
            const auto address = bench_wifi_source();
            if (!address || (version & 1) || !bench_wifi_online() || version != bench_wifi_generation()) {
                upload_state = address ? "offline" : "no_source";
                vTaskDelay(pdMS_TO_TICKS(250));
                continue;
            }
            const Job job{r.boot, {r.sequence, r.time_ms, r.ppm, r.temp_mc, r.rh_milli}, address, version};
            if (repeated) {
                ++retries;
            }
            const auto begin = esp_timer_get_time();
            auto result = put(job);
            if (!current(job)) {
                result = std::unexpected(Failure::retired);
            }
            std::printf("SEND boot=%016" PRIx64 " seq=%" PRIu32 " result=%s us=%" PRId64 " stack=%u\n",
                        r.boot, r.sequence, label(result), esp_timer_get_time() - begin, stack());
            if (result) {
                upload_state = "ready";
                const Event ack{Kind::receipt, r};
                while (available && xQueueSend(inbox, &ack, pdMS_TO_TICKS(100)) != pdPASS) {}
                break;
            }
            upload_state = label(result);
            ++failed;
            repeated = true;
            switch (result.error()) {
            case Failure::transport:
            case Failure::busy:
                vTaskDelay(pdMS_TO_TICKS(delay_ms));
                delay_ms = std::min<std::uint32_t>(delay_ms * 2, 15'000);
                break;
            case Failure::retired:
                break;  // Recheck the route before building the next request.
            case Failure::setup:
            case Failure::certificate:
            case Failure::refused:
            case Failure::bad_reply:
                wait_for_repair(job);
                break;
            }
        }
        if (!available) {
            break;
        }
    }
    vTaskDelete(nullptr);
}

}  // namespace

esp_err_t start() {
    if (inbox) {
        return ESP_ERR_INVALID_STATE;
    }
    if (auto opened = outbox.open(); !opened) {
        fault(opened.error());
        return ESP_FAIL;
    }
    store_issue = "unavailable";
    queued = outbox.size();
    std::printf("STORE ready depth=%u capacity=%u\n", unsigned(outbox.size()), unsigned(outbox.capacity()));
    inbox = xQueueCreate(5, sizeof(Event));
    outgoing = xQueueCreate(1, sizeof(Sample));
    TaskHandle_t worker{};
    if (inbox && outgoing &&
        xTaskCreate(upload_task, "upload", 8192, nullptr, 2, &worker) == pdPASS) {
        store_issue = nullptr;
        available = true;
        if (xTaskCreate(store_task, "outbox", 4096, nullptr, 3, nullptr) == pdPASS) {
            return ESP_OK;
        }
        store_issue = "unavailable";
        available = false;
        vTaskDelete(worker);
    }
    if (inbox) {
        vQueueDelete(inbox);
        inbox = nullptr;
    }
    if (outgoing) {
        vQueueDelete(outgoing);
        outgoing = nullptr;
    }
    return ESP_ERR_NO_MEM;
}

Offer offer(std::uint64_t boot, const Reading& r) {
    if (!available) {
        ++unavailable;
        return Offer::unavailable;
    }
    const Event event{Kind::reading, {boot, r.time_ms, destination, r.sequence, r.temp_mc, r.rh_milli, r.ppm}};
    ++queued;
    if (xQueueSend(inbox, &event, 0) != pdPASS) {
        --queued;
        ++inbox_full;
        return Offer::full;
    }
    return Offer::queued;
}

Stats stats() {
    const auto issue = store_issue.load();
    const OutboxStatus status{issue ? issue : upload_state.load(), inbox_full, flash_full, unavailable};
    const auto dropped = status.inbox_full + status.flash_full + status.unavailable;
    return {queued, sent, dropped, failed, retries, status};
}

}  // namespace room::archive
