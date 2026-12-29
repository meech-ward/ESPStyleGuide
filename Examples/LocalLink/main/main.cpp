#include "bench_wifi.h"

#include <esp_event.h>
#include <esp_netif.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cstdio>

namespace {
void on_lease(void*, esp_event_base_t, std::int32_t, void* data) {
    const auto& lease = *static_cast<ip_event_assigned_ip_to_client_t*>(data);
    std::printf("LINK station=" IPSTR "\n", IP2STR(&lease.ip));
}
}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(bench_wifi_ap());
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_ASSIGNED_IP_TO_CLIENT, on_lease, nullptr));
    while (true) {
        wifi_sta_list_t clients{};
        if (esp_wifi_ap_get_sta_list(&clients) == ESP_OK) {
            std::printf("LINK clients=%d", clients.num);
            for (int i = 0; i < clients.num; ++i) {
                std::printf(" rssi=%d", clients.sta[i].rssi);
            }
            std::putchar('\n');
            std::fflush(stdout);
        }
        vTaskDelay(pdMS_TO_TICKS(3000));
    }
}
