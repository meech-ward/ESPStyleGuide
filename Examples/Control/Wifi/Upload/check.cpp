// Drive the actual upload task synchronously, injecting arrivals and cancellation
// at precise blocking points. ESP-IDF's scheduler and TLS are not simulated.
#include "transfer.hpp"
#include "upload.hpp"

#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string_view>

struct Queue {
    std::byte slots[2][12];
    unsigned head{}, used{};
};

namespace {
Queue queue;
Task worker{};
std::uint32_t ip{}, generation{};
bool changing{};
unsigned delays{};
unsigned calls{};

void check(unsigned accepted, unsigned full, unsigned sent, unsigned failed, unsigned stale, unsigned retries) {
    const auto s = upload::stats();
    assert(s.skipped == 3 && s.accepted == accepted && s.full == full);
    assert(s.sent == sent && s.failed == failed && s.stale == stale && s.retries == retries);
    assert(s.accepted == s.sent + s.failed + s.stale + queue.used);
}

void next_batch() {
    switch (calls) {
    case 3:
        // 5 became stale in flight. 7 was discarded before opening a socket.
        check(3, 2, 1, 0, 2, 1);
        upload::offer(9, 409);
        upload::offer(10, 410);
        break;
    case 4:
        // A destination change during backoff cancelled the retry of 9.
        check(5, 2, 1, 0, 4, 1);
        upload::offer(11, 411);
        upload::offer(12, 412);
        break;
    case 7:
        check(7, 2, 1, 2, 4, 2);
        upload::offer(13, 413);
        upload::offer(14, 414);
        break;
    case 10:
        check(9, 2, 3, 2, 4, 3);
        assert(delays == 4);
        std::puts("Upload worker passed. Capacity, generation changes, retry limits and recovery.");
        std::exit(EXIT_SUCCESS);
    default:
        std::abort();
    }
}
}  // namespace

std::uint32_t bench_wifi_source() {
    if (changing) {
        generation += 2;
    }
    return ip;
}

std::uint32_t bench_wifi_generation() { return generation; }

QueueHandle_t xQueueCreate(unsigned length, std::size_t bytes) {
    assert(length == 2 && bytes == sizeof(queue.slots[0]));
    return &queue;
}

int xQueueSend(QueueHandle_t q, const void* item, unsigned wait) {
    assert(q == &queue && wait == 0);
    if (q->used == 2) {
        return 0;
    }
    std::memcpy(q->slots[(q->head + q->used) % 2], item, sizeof(q->slots[0]));
    ++q->used;
    return pdPASS;
}

int xQueueReceive(QueueHandle_t q, void* item, unsigned wait) {
    assert(q == &queue && wait == portMAX_DELAY);
    if (!q->used) {
        next_batch();
    }
    assert(q->used);
    std::memcpy(item, q->slots[q->head], sizeof(q->slots[0]));
    q->head = 1 - q->head;
    --q->used;
    return pdPASS;
}

int xTaskCreate(Task task, const char*, unsigned, void*, unsigned, void*) {
    worker = task;
    return pdPASS;
}

void vTaskDelay(unsigned ticks) {
    assert(ticks == 25);
    if (++delays == 2) {
        generation += 2;  // Simulate a disconnect even though the address is unchanged.
    }
}

namespace telemetry {
const char* label(Result result) { return result ? "mock-ack" : "mock-error"; }

Result put(const char* address, const char* name, Reading item, Trace&) {
    constexpr std::array expected{4u, 4u, 5u, 9u, 11u, 11u, 12u, 13u, 14u, 14u};
    assert(calls < expected.size() && item.sequence == expected[calls] && item.value == 400 + item.sequence);
    assert(std::string_view{address} == "192.0.2.1" && std::string_view{name} == "telemetry.test");
    switch (++calls) {
    case 1:
        upload::offer(7, 407);
        upload::offer(8, 408);  // One active and two queued. Reject the newest.
        return std::unexpected(Failure::busy);
    case 3:
        generation += 2;  // The response arrived after the source changed.
        return {};
    case 4:
    case 9:
        return std::unexpected(Failure::timeout);
    case 5:
    case 6:
        return std::unexpected(Failure::busy);
    case 7:
        return std::unexpected(Failure::size);
    default:
        return {};
    }
}
}  // namespace telemetry

int main() {
    assert(upload::start() == ESP_OK && worker);
    upload::offer(1, 401);  // No destination.
    ip = inet_addr("192.0.2.1");
    generation = 1;
    upload::offer(2, 402);  // Odd generation. Change in progress.
    generation = 2;
    changing = true;
    upload::offer(3, 403);  // Generation changed during selection.
    changing = false;
    upload::offer(4, 404);
    upload::offer(5, 405);
    upload::offer(6, 406);
    check(2, 1, 0, 0, 0, 0);
    worker(nullptr);
    std::abort();
}
