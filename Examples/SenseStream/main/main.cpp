#include "capture.hpp"
#include "viewer.hpp"
#include "bench_wifi.h"

#include <esp_heap_caps.h>
#include <esp_psram.h>
#include <esp_timer.h>
#include <freertos/task.h>
#include <freertos/queue.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <mutex>

namespace {
constexpr unsigned internal = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
Streams streams{};
TaskHandle_t camera{};
TaskHandle_t microphone{};
std::array<std::uint8_t*, slot_count> slots{};

struct Transfer {
    int socket{-1};
    std::int64_t deadline_us{};
    std::int64_t waiting_since_us{};
    bool prefer_video{true};
    bool video_failed{};
    bool audio_failed{};
    unsigned video{};
    unsigned audio{};
    std::int64_t worst_send_us{};
    std::int64_t worst_wait_us{};
};

// Only the TCP and HTTP server tasks contend for this one active transfer.
// Sensor tasks never need this lock, even when the viewer stops reading.
std::mutex viewer;
Transfer current;

[[nodiscard]] bool send_block(Peer peer, Transfer& tx, char type, unsigned sequence,
                              std::int64_t started_us, const void* data, std::size_t size) {
    const auto start = esp_timer_get_time();
    const auto age = start - started_us;
    char header[96];
    const auto length = std::snprintf(header, sizeof(header), "%c %u %" PRId64 " %zu\n",
                                      type, sequence, age, size);
    if (length <= 0 || std::size_t(length) >= sizeof(header) ||
        !peer.write(header, length) || !peer.write(data, size)) {
        return false;
    }
    tx.worst_send_us = std::max(tx.worst_send_us, esp_timer_get_time() - start);
    return true;
}

[[nodiscard]] bool stopped() {
    return streams.audio_done && streams.video_done;
}

[[nodiscard]] Response finish(Peer peer, const Transfer& tx) {
    const auto& v = streams.video;
    const auto& a = streams.audio;
    char summary[512];
    const int length = std::snprintf(summary, sizeof(summary),
        "END camera=%d acquired=%u returned=%u replaced=%u video=%u camera_us=%" PRId64
        " hold_us=%" PRId64 " mic=%d blocks=%u dropped=%u dma=%u audio=%u mic_us=%" PRId64
        " send_us=%" PRId64 " credit_us=%" PRId64 " free=%zu min=%zu largest=%zu psram=%zu"
        " slots=%u stack=%u camera_stack=%u mic_stack=%u\n",
        v.status, v.acquired, v.returned, v.replaced, tx.video, v.elapsed_us, v.max_hold_us,
        a.status, a.captured, a.dropped, a.dma_overflows, tx.audio, a.elapsed_us,
        tx.worst_send_us, tx.worst_wait_us,
        heap_caps_get_free_size(internal), heap_caps_get_minimum_free_size(internal),
        heap_caps_get_largest_free_block(internal), heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
        static_cast<unsigned>(uxQueueMessagesWaiting(streams.free_slots)),
        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)), v.stack_left, a.stack_left);
    if (length <= 0 || std::size_t(length) >= sizeof(summary) || !peer.write(summary, length)) {
        std::puts("STREAM summary not delivered");
        return Response::rejected;
    }
    std::fputs(summary, stdout);
    return Response::done;
}

// Observe completion before checking both queues. A later observation
// could miss the final publish between an empty read and producer exit.
[[nodiscard]] Response transfer(Peer peer, Transfer& tx, std::uint8_t credit) {
    while (esp_timer_get_time() < tx.deadline_us) {
        if (!credit) {
            tx.waiting_since_us = esp_timer_get_time();
            return Response::ready;
        }
        const bool last = stopped();
        if (tx.prefer_video || uxQueueMessagesWaiting(streams.tones) == 0) {
            Preview frame{};
            if (xQueueReceive(streams.preview, &frame, 0) == pdTRUE) {
                const auto sent = send_block(peer, tx, 'V', frame.sequence, frame.started_us,
                                             frame.slot, frame.size);
                tx.video_failed = !sent;
                if (sent) {
                    ++tx.video;
                }
                if (xQueueSend(streams.free_slots, &frame.slot, 0) != pdTRUE || !sent) {
                    return Response::rejected;
                }
                --credit;
                tx.prefer_video = false;
                continue;
            }
        }
        Tone tone{};
        if (xQueueReceive(streams.tones, &tone, 0) == pdTRUE) {
            if (!send_block(peer, tx, 'A', tone.sequence, tone.captured_us,
                            tone.pcm.data(), sizeof(tone.pcm))) {
                tx.audio_failed = true;
                return Response::rejected;
            }
            ++tx.audio;
            --credit;
            tx.prefer_video = true;
            continue;
        }
        if (last) {
            return finish(peer, tx);
        }
        vTaskDelay(1);
    }
    return Response::rejected;
}

[[nodiscard]] Response start(Peer peer, std::uint8_t mode) {
    if ((mode != 'A' && mode != 'V' && mode != 'B' && mode != 'L') || !peer.write("BEGIN\n", 6)) {
        return Response::rejected;
    }
    // Both workers are idle here, including after a peer disconnected.
    xQueueReset(streams.free_slots);
    xQueueReset(streams.preview);
    xQueueReset(streams.tones);
    for (auto* slot : slots) {
        if (xQueueSend(streams.free_slots, &slot, 0) != pdTRUE) {
            return Response::rejected;
        }
    }
    streams.video = {};
    streams.audio = {};
    streams.batches = mode == 'L' ? 2 : 1;
    streams.cancel = false;
    if (mode != 'A') {
        streams.video_done = false;
        xTaskNotifyGive(camera);
    }
    if (mode != 'V') {
        streams.audio_done = false;
        xTaskNotifyGive(microphone);
    }

    const auto now = esp_timer_get_time();
    current = {.socket = peer.socket, .deadline_us = now + 20'000'000, .waiting_since_us = now};
    return Response::ready;
}

void cancel() {
    const auto start = esp_timer_get_time();
    streams.cancel = true;
    while (!stopped()) {
        vTaskDelay(1);
    }
    const auto joined = esp_timer_get_time() - start;
    // Both producers have stopped. Snapshot pending records before the next
    // start resets the queues. Completed sends do not imply peer receipt.
    const auto& v = streams.video;
    const auto& a = streams.audio;
    const auto slots_free = static_cast<unsigned>(uxQueueMessagesWaiting(streams.free_slots));
    const auto frames = static_cast<unsigned>(uxQueueMessagesWaiting(streams.preview));
    const auto blocks = static_cast<unsigned>(uxQueueMessagesWaiting(streams.tones));
    std::printf("STREAM cancelled acquired=%u returned=%u blocks=%u camera=%d mic=%d dma=%u"
                " warmup=%u replaced=%u dropped=%u video=%u audio=%u v_pending=%u a_pending=%u"
                " v_failed=%d a_failed=%d slots=%u join_us=%" PRId64
                " free=%zu psram=%zu camera_stack=%u mic_stack=%u\n",
                v.acquired, v.returned, a.captured, v.status, a.status, a.dma_overflows,
                v.warmup, v.replaced, a.dropped, current.video, current.audio, frames, blocks,
                current.video_failed, current.audio_failed, slots_free, joined,
                heap_caps_get_free_size(internal), heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
                v.stack_left, a.stack_left);
#if CONFIG_SENSE_STREAM_LOOPBACK
    const bool balanced = v.status == ESP_OK && a.status == ESP_OK && !a.dma_overflows &&
        !current.video_failed && !current.audio_failed && v.acquired == v.returned &&
        v.acquired == v.replaced + current.video + frames &&
        a.captured == a.dropped + current.audio + blocks && slots_free + frames == slot_count;
#endif
    current = {};
#if CONFIG_SENSE_STREAM_LOOPBACK
    probe = balanced ? Probe::joined : Probe::failed;
#endif
}

[[nodiscard]] esp_err_t prepare() {
    if (!esp_psram_is_initialized()) {
        return ESP_ERR_NO_MEM;
    }
    streams.preview = xQueueCreate(1, sizeof(Preview));
    streams.free_slots = xQueueCreate(slot_count, sizeof(std::uint8_t*));
    streams.tones = xQueueCreate(fifo_blocks, sizeof(Tone));
    if (!streams.preview || !streams.free_slots || !streams.tones) {
        return ESP_ERR_NO_MEM;
    }
    for (auto& slot : slots) {
        slot = static_cast<std::uint8_t*>(heap_caps_malloc(frame_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
        if (!slot) {
            return ESP_ERR_NO_MEM;
        }
    }
    if (xTaskCreate(camera_task, "bars", 6144, &streams, 5, &camera) != pdPASS ||
        xTaskCreate(microphone_task, "tone", 6144, &streams, 6, &microphone) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

}  // namespace

Response receive(Peer peer, std::uint8_t command) {
    std::unique_lock lock{viewer, std::try_to_lock};
    if (!lock) {
        return Response::rejected;
    }
    const auto now = esp_timer_get_time();
    if (current.socket != -1 &&
        (now >= current.deadline_us || now - current.waiting_since_us >= 4'000'000)) {
        // The old peer may still have an idle WebSocket. It no longer owns
        // the workers. Its eventual close cannot cancel the new session.
        const bool expired = peer.socket == current.socket;
        cancel();
        if (expired) {
            return Response::rejected;
        }
    }
    if (current.socket == -1) {
        return start(peer, command);
    }
    if (current.socket != peer.socket || !command || command > 160) {
        return Response::rejected;
    }
    current.worst_wait_us = std::max(current.worst_wait_us, now - current.waiting_since_us);
    const auto result = transfer(peer, current, command);
    if (result == Response::done) {
        current = {};
    }
    return result;
}

void disconnect(int socket) {
    std::lock_guard lock{viewer};
    if (socket == current.socket) {
        cancel();
    }
}

#if CONFIG_SENSE_STREAM_LOOPBACK
void start_loopback();
#endif

extern "C" void app_main() {
#if CONFIG_SENSE_STREAM_LOOPBACK
    start_loopback();
#else
    ESP_ERROR_CHECK(bench_wifi_start());
#endif
    ESP_ERROR_CHECK(prepare());
    std::printf("STREAM slots=%u tone_bytes=%zu\n", slot_count, sizeof(Tone));
    serve_viewers();
}
