#include "bench_wifi.h"
#include "outbound.hpp"
#include "protocol.hpp"

#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

namespace {
say::Conversation conversation;

std::size_t respond(unsigned session, std::string_view text, std::chrono::milliseconds,
                    std::span<char> reply) {
    if (text != "INFO") {
        return conversation.reply(text, reply);
    }
    constexpr auto caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    const int n = std::snprintf(reply.data(), reply.size(),
        "INFO session=%u heap=%zu minimum=%zu largest=%zu stack=%u", session,
        heap_caps_get_free_size(caps), heap_caps_get_minimum_free_size(caps),
        heap_caps_get_largest_free_block(caps),
        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    return n > 0 && static_cast<std::size_t>(n) < reply.size() ? n : 0;
}
}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(bench_wifi_start());
    outbound::run({
        .connected = [](unsigned session) { conversation.begin(session); },
        .message = respond,
        .disconnected = [](unsigned) { conversation = {}; },
    });
}
