#include "archive.hpp"
#include "flash_ring.hpp"
#include "model.hpp"

#include <esp_event.h>
#include <esp_private/partition_linux.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <optional>
#include <string_view>

namespace {

namespace archive = room::archive;

void submit(std::uint64_t boot, room::Reading sample) {
    if (archive::offer(boot, sample) != archive::Offer::queued) {
        std::_Exit(1);
    }
}

void exercise(std::string_view mode) {
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(archive::start());
    if (mode == "repair") {
        submit(0xabc1, {1, 5000, 850, -1234, 65000});
    } else if (mode == "lost") {
        submit(0xabc2, {1, 5300, 770, 21000, 42000});
    } else if (mode != "resume") {
        std::_Exit(1);
    }

    bool added = false;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(20));
        const auto stats = archive::stats();
        const std::string_view state{stats.outbox.state};
        if (mode == "repair" && !added && stats.failed == 1 && state == "refused") {
            // Accept another reading while the first is waiting for a probe.
            if (stats.queued != 1 || stats.sent || stats.retries) {
                std::_Exit(1);
            }
            submit(0xabc1, {2, 10000, 860, -1280, 66000});
            added = true;
            continue;
        }
        // Exit during the 500 ms backoff. A new process must recover the head.
        if (mode == "lost" ? stats.failed && state == "transport" : !stats.queued) {
            std::printf("RESULT state=%s queued=%u sent=%u dropped=%u failed=%u retries=%u\n",
                        stats.outbox.state, stats.queued, stats.sent, stats.dropped, stats.failed, stats.retries);
            return;
        }
    }
}

}  // namespace

extern "C" void app_main() {
    auto* config = esp_partition_get_file_mmap_ctrl_input();
    constexpr char image[] = "flash.bin";
    static_assert(sizeof(image) <= sizeof(config->flash_file_name));
    std::memcpy(config->flash_file_name, image, sizeof(image));
    const auto* trial = std::getenv("ROOM_TRIAL");
    if (!trial) {
        std::_Exit(1);
    }
    const std::string_view mode{trial};
    if (mode == "empty") {
        // Open in a final process with neither worker running.
        offline::FlashRing ring;
        if (!ring.open() || ring.size() || ring.oldest() != offline::Next{std::nullopt}) {
            std::_Exit(1);
        }
        std::puts("RESULT empty");
    } else {
        exercise(mode);
    }
    std::fflush(stdout);
    std::_Exit(0);
}
