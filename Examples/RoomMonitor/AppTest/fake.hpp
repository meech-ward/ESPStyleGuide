#pragma once

#include <esp_err.h>
#include <sdkconfig.h>
#include <cstddef>
#include <cstdint>

struct App {
    std::uint8_t app_elf_sha256[32]{};
};
inline const App* esp_app_get_description() {
    static App app;
    return &app;
}
void esp_fill_random(void*, std::size_t);
esp_err_t bench_wifi_init_station();
esp_err_t bench_wifi_join();
using Task = void (*)(void*);
int xTaskCreate(Task, const char*, unsigned, void*, unsigned, void*);
constexpr unsigned MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2;
constexpr int pdPASS = 1;
inline std::size_t heap_caps_get_minimum_free_size(unsigned) { return 0; }
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 0; }
