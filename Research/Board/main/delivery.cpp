#include <recording/recorder.hpp>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include <atomic>
#include <cstdio>
#include <new>
#include <type_traits>
#include <variant>

namespace {

using recording::Reading;
using recording::Status;
constexpr unsigned first = 17;
constexpr unsigned count = 100;
constexpr unsigned end = first + count;
constexpr TickType_t timeout = pdMS_TO_TICKS(1000);

struct Scenario {
    const char* name;
    unsigned stall_at;
    unsigned length;
    unsigned interior;
    unsigned tail;
};
constexpr Scenario cases[] = {
    {"normal", count, 0, 0, 0},
    {"middle", 30, 12, 8, 0},
    {"tail", 90, 10, 0, 6},
};

struct Message {
    unsigned sequence;
    Reading reading;
    bool finish;
};
struct Progress {
    unsigned next;
    unsigned refused;
    unsigned sender_core;
    bool finish_sent;
};
static_assert(std::is_trivially_copyable_v<Message> && std::is_trivially_copyable_v<Progress>);

// Each task leaves exactly once, even on timeout. The last one releases the
// queues so neither task can delete a queue while its peer is returning from it.
struct Session {
    const Scenario& test;
    QueueHandle_t data = xQueueCreate(4, sizeof(Message));
    QueueHandle_t progress = xQueueCreate(1, sizeof(Progress));
    QueueHandle_t drained = xQueueCreate(1, sizeof(unsigned));
    std::atomic<unsigned> users{2};

    ~Session() {
        if (data) {
            vQueueDelete(data);
        }
        if (progress) {
            vQueueDelete(progress);
        }
        if (drained) {
            vQueueDelete(drained);
        }
    }

    void leave() {
        if (users.fetch_sub(1) == 1) {
            delete this;
        }
    }
};

void produce(Session& session) {
    Progress step{first, 0, static_cast<unsigned>(xPortGetCoreID()), false};
    while (step.next < end) {
        // Withhold the reader's turn until the entire burst has been offered.
        const auto burst = step.next == first + session.test.stall_at ? session.test.length : 1u;
        for (unsigned i = 0; i < burst; ++i) {
            const Message sample{step.next++, {60}, false};
            if (xQueueSend(session.data, &sample, 0) != pdTRUE) {
                ++step.refused;
            }
        }
        if (step.next == end) {
            const Message done{end, {}, true};
            step.finish_sent = xQueueSend(session.data, &done, 0) == pdTRUE;
        }
        // The last progress message carries the exclusive end on a separate queue.
        if (xQueueSend(session.progress, &step, timeout) != pdTRUE || step.next == end) {
            return;
        }
        unsigned ack{};
        if (xQueueReceive(session.drained, &ack, timeout) != pdTRUE || ack != step.next) {
            return;
        }
    }
}

void sender(void* context) {
    auto& session = *static_cast<Session*>(context);
    produce(session);
    session.leave();
    vTaskDelete(nullptr);
}

bool consume(Session& session, unsigned reader) {
    recording::Recorder<128> ring;
    Progress step{};
    unsigned next = first;
    unsigned interior = 0;
    unsigned acknowledged = first;
    bool saw_end = false;
    while (acknowledged < end) {
        if (xQueueReceive(session.progress, &step, timeout) != pdTRUE ||
            step.sender_core == reader || step.next <= acknowledged || step.next > end) {
            return false;
        }
        Message item{};
        while (xQueueReceive(session.data, &item, 0) == pdTRUE) {
            if (saw_end) {
                return false;
            }
            if (item.finish) {
                if (item.sequence != end || step.next != end) {
                    return false;
                }
                saw_end = true;
                ring.finish();
            } else {
                if (item.sequence < next || item.sequence >= step.next) {
                    return false;
                }
                interior += item.sequence - next;
                next = item.sequence + 1;
                ring.offer(item.reading);
            }
        }
        acknowledged = step.next;
        if (acknowledged < end && xQueueSend(session.drained, &acknowledged, timeout) != pdTRUE) {
            return false;
        }
    }

    unsigned delivered = 0;
    const auto local = saw_end ? Status::finished : Status::waiting;
    for (;;) {
        const auto result = ring.poll();
        if (const auto* sample = std::get_if<Reading>(&result)) {
            if (sample->millivolts != 60 || ++delivered > count) {
                return false;
            }
        } else {
            if (result != recording::Item{local}) {
                return false;
            }
            break;
        }
    }
    const auto tail = step.next - next;
    const auto& test = session.test;
    if (interior != test.interior || tail != test.tail || saw_end != step.finish_sent ||
        saw_end != (test.tail == 0) || step.refused != interior + tail ||
        delivered + step.refused != step.next - first) {
        return false;
    }
    // Having drained the data queue, we can now act on the reliable end.
    ring.finish();
    if (ring.poll() != recording::Item{Status::finished}) {
        return false;
    }
    std::printf("DELIVERY case=%s produced=%u delivered=%u interior=%u tail=%u refused=%u "
                "local=%s end=%u sender_core=%u reader_core=%u\n",
                test.name, count, delivered, interior, tail, step.refused,
                saw_end ? "finished" : "waiting", step.next, step.sender_core, reader);
    return true;
}

bool play(const Scenario& test) {
    const auto reader = static_cast<unsigned>(xPortGetCoreID());
    auto* session = new (std::nothrow) Session{test};
    if (!session || !session->data || !session->progress || !session->drained ||
        xTaskCreatePinnedToCore(sender, "samples", 4096, session, uxTaskPriorityGet(nullptr),
                                nullptr, 1 - reader) != pdPASS) {
        delete session;
        return false;
    }
    const bool passed = consume(*session, reader);
    session->leave();
    return passed;
}

}  // namespace

bool check_delivery() {
    if (configNUMBER_OF_CORES != 2) {
        std::puts("DELIVERY_FAIL stage=cores");
        return false;
    }
    for (const auto& test : cases) {
        if (!play(test)) {
            std::printf("DELIVERY_FAIL case=%s\n", test.name);
            return false;
        }
    }
    return true;
}
