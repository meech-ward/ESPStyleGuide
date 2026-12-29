#include "archive.hpp"
#include "ble.hpp"
#include "sample.hpp"
#include "settings.hpp"
#include "transfer.hpp"
#include "web.hpp"

#include <bench_wifi.h>
#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <esp_random.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cinttypes>
#include <cstdio>
#include <limits>

#if !CONFIG_CONTROL_USE_SCD4X
#error "RoomMonitor requires the physical sampler"
#endif

namespace {

std::uint64_t boot_id() {
    std::uint64_t value{};
    do {
        esp_fill_random(&value, sizeof(value));
    } while (!value);
    return value;  // Scopes revisions and reading IDs. Never a credential.
}

room::Service& monitor() {
    static room::Settings settings;
    static room::Service service{boot_id(), settings};
    return service;
}

void publish(history::Reading raw) {
    if (raw.ppm > 65'535 || raw.rh_milli < 0 || raw.rh_milli > 100'000 ||
        raw.temp_mc < -45'000 || raw.temp_mc > 130'000) {
        monitor().fault(ESP_ERR_INVALID_RESPONSE);
        std::printf("ROOM invalid conversion=%d\n", ESP_ERR_INVALID_RESPONSE);
        return;
    }
    const auto state = monitor().record(raw.time_ms, static_cast<std::uint16_t>(raw.ppm),
                                        raw.temp_mc, static_cast<unsigned>(raw.rh_milli));
    const auto& reading = *state.reading;
    const auto result = room::archive::offer(state.boot, reading);
    std::printf("ROOM seq=%" PRIu32 " ms=%" PRIu64 " ppm=%u temp_mc=%d rh_milli=%u "
                "rev=%" PRIu32 " limit=%d streak=%u archive=%s stack=%u minimum=%zu\n",
                reading.sequence, reading.time_ms, unsigned(reading.ppm), reading.temp_mc, reading.rh_milli,
                state.revision, state.limit ? int(*state.limit) : -1, unsigned(state.streak),
                room::archive::label(result),
                unsigned(uxTaskGetStackHighWaterMark(nullptr)),
                heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
}

void sampler(void*) {
    for (;;) {
        // The shared sampler holds the sensor across conversions and retries
        // outstanding cleanup at the start of the next batch.
        const auto status = sample(std::numeric_limits<unsigned>::max(), publish);
        if (status != ESP_OK) {
            monitor().fault(status);
            std::printf("ROOM fault=%d retry_ms=2000\n", status);
            vTaskDelay(pdMS_TO_TICKS(2000));
        }
    }
}

}  // namespace

extern "C" void app_main() {
    // bench_wifi owns shared NVS, USB and the network event loop. Local
    // operations have no dependency on USB provisioning or DHCP after init.
    const auto station = bench_wifi_init_station();
    auto& service = monitor();
    const auto state = service.snapshot();
    std::printf("ROOM boot=%016" PRIx64 " storage=%d station=%d elf=",
                state.boot, state.storage_error, station);
    for (const auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::putchar('\n');
    if (const auto status = room::archive::start(); status != ESP_OK) {
        std::printf("ROOM archive unavailable=%d\n", status);
    }
    if (xTaskCreate(sampler, "room_sensor", 5120, nullptr, 4, nullptr) != pdPASS) {
        service.fault(ESP_ERR_NO_MEM);
        std::printf("ROOM sampler unavailable=%d\n", ESP_ERR_NO_MEM);
    }
    if (station != ESP_OK) {
        return;  // The sampler still runs. Shared station initialization failed.
    }
    if (const auto status = room::start_ble(service); status != ESP_OK) {
        std::printf("ROOM BLE unavailable=%d\n", status);
    }
    telemetry::sync_clock();
    if (const auto status = bench_wifi_join(); status != ESP_OK) {
        std::printf("ROOM join failed=%d\n", status);
        return;
    }
    const auto status = room::start_web(service);
    std::printf("ROOM HTTP status=%d port=80\n", status);
}
