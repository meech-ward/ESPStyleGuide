#include "checks.hpp"
#include "retry.hpp"

#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cinttypes>
#include <cstdio>

namespace {

constexpr unsigned runs = 4096;

// Time the decision path with immediate synthetic completions. No radio or timer waits.
template<class Workflow>
std::int64_t measure() {
    using retry::Action;
    using retry::Step;
    Workflow job;
    const auto start = esp_timer_get_time();
    for (unsigned run = 1; run <= runs; ++run) {
        auto next = job.start(run);
        while (next.pending()) {
            const auto reply = job.complete(next, next.attempt == 3);
            if (!reply) {
                return -1;
            }
            next = *reply;
        }
        if (next != Action{run, Step::ready, 3}) {
            return -1;
        }
    }
    return esp_timer_get_time() - start;
}

}  // namespace

extern "C" void app_main() {
    const auto& app = *esp_app_get_description();
    for (unsigned batch = 1;; ++batch) {
        retry::frames = {};
        bool passed = retry::check_lifetimes();
        const auto direct = measure<retry::Direct>();
        const auto suspended = measure<retry::Suspended>();
        const auto& stats = retry::frames;
        const bool healthy = heap_caps_check_integrity_all(false);
        passed = passed && direct > 0 && suspended > 0 && healthy &&
                 stats.allocated == runs + 18 && stats.allocated == stats.freed && stats.peak == 1;

        std::printf("ASYNC sdk=%s chip=%s elf=", app.idf_ver, CONFIG_IDF_TARGET);
        for (auto byte : app.app_elf_sha256) {
            std::printf("%02x", static_cast<unsigned>(byte));
        }
        std::printf(" batch=%u runs=%u direct=%zu suspended=%zu frame=%zu alloc=%u free=%u peak=%u"
                    " direct_us=%" PRId64 " suspended_us=%" PRId64 " heap_ok=%d result=%s\n",
                    batch, runs, sizeof(retry::Direct), sizeof(retry::Suspended), stats.bytes,
                    stats.allocated, stats.freed, stats.peak, direct, suspended,
                    healthy, passed ? "PASS" : "FAIL");
        std::fflush(stdout);
        if (!passed) {
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}
