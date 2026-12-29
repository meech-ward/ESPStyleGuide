#include "exercise.hpp"

#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <psa/crypto.h>

#include <cstdio>

extern "C" void app_main() {
    vTaskDelay(pdMS_TO_TICKS(1500));
    std::printf("RECEIPT target=%s sdk=%s frame=%u radio=off storage=ram\n",
                CONFIG_IDF_TARGET, esp_app_get_description()->idf_ver,
                static_cast<unsigned>(receipt::Frame{}.size()));
    if (psa_crypto_init() != PSA_SUCCESS || !exercise::refusals() || !exercise::round_trip()) {
        std::puts("RECEIPT failed preflight");
        return;
    }
    constexpr unsigned runs = 100;
    const auto before = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    const auto start = esp_timer_get_time();
    for (unsigned i = 0; i < runs; ++i) {
        if (!exercise::round_trip()) {
            std::printf("RECEIPT failed index=%u\n", i);
            return;
        }
    }
    const auto elapsed = esp_timer_get_time() - start;
    const auto after = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    std::printf("RECEIPT pass runs=%u total_us=%lld internal_before=%zu internal_after=%zu stack_free_min=%u\n",
                runs, static_cast<long long>(elapsed), before, after,
                static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
}
