// The same filter, deadline and server tests as on the host. No radio driver.
#include <esp_app_desc.h>
#include <esp_netif.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cstdio>

void verify_probe();

extern "C" void app_main() {
    std::printf("LOCAL boot elf=");
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", byte);
    }
    std::puts("");
    ESP_ERROR_CHECK(esp_netif_init());
    for (unsigned pass = 1; pass <= 3; ++pass) {
        const auto start = esp_timer_get_time();
        verify_probe();
        const auto elapsed = esp_timer_get_time() - start;
        std::printf("LOCAL ok pass=%u elapsed_us=%lld stack_free_min=%u\n", pass,
                    static_cast<long long>(elapsed),
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    }
    std::puts("LOCAL done");
}
