#pragma once

#include <arpa/inet.h>
#include <cstdint>
#include <utility>

using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NO_MEM = 1, ESP_ERR_INVALID_STATE = 2;
#define ESP_RETURN_ON_ERROR(call, tag, ...) do { (void)(tag); if (const auto e = (call); e != ESP_OK) return e; } while (0)
inline const char* esp_err_to_name(int rc) { return rc == ESP_OK ? "ESP_OK" : "ESP_FAIL"; }

using EventBits_t = unsigned;
using TickType_t = unsigned;
using EventGroupHandle_t = EventBits_t*;
constexpr unsigned BIT0 = 1, BIT1 = 2, pdPASS = 1, pdFALSE = 0, portMAX_DELAY = ~0u;
constexpr unsigned pdMS_TO_TICKS(unsigned ms) { return ms / 10; }
inline EventGroupHandle_t xEventGroupCreate() {
    static EventBits_t bits;
    return &bits;
}
inline EventBits_t xEventGroupGetBits(EventGroupHandle_t group) { return *group; }
inline EventBits_t xEventGroupSetBits(EventGroupHandle_t group, EventBits_t mask) { return *group |= mask; }
inline EventBits_t xEventGroupClearBits(EventGroupHandle_t group, EventBits_t mask) {
    return std::exchange(*group, *group & ~mask);
}
using Task = void (*)(void*);
int xTaskCreate(Task, const char*, unsigned, void*, unsigned, void*);
EventBits_t xEventGroupWaitBits(EventGroupHandle_t, EventBits_t, int, int, TickType_t);
std::int64_t esp_timer_get_time();
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 0; }
inline unsigned esp_get_free_heap_size() { return 0; }

using esp_event_base_t = int;
using Handler = void (*)(void*, esp_event_base_t, std::int32_t, void*);
constexpr int WIFI_EVENT = 0, IP_EVENT = 1;
constexpr int WIFI_EVENT_STA_CONNECTED = 0, WIFI_EVENT_STA_DISCONNECTED = 1, IP_EVENT_STA_GOT_IP = 0;
struct wifi_event_sta_disconnected_t { unsigned reason; int rssi; };
struct esp_netif_ip_info_t { unsigned ip; };
struct ip_event_got_ip_t { esp_netif_ip_info_t ip_info; };
#define IPSTR "192.0.2.%u"
#define IP2STR(addr) (*(addr))
int esp_event_handler_register(esp_event_base_t, std::int32_t, Handler, void*);
int esp_wifi_connect();
int esp_wifi_disconnect();
int usb_serial_jtag_read_bytes(char*, unsigned, TickType_t);

// Provisioning and radio setup complete immediately.
#define CONFIG_IDF_TARGET "host"
struct App { const char* project_name; std::uint8_t app_elf_sha256[32]; };
inline const App* esp_app_get_description() {
    static App app{"bench", {}};
    return &app;
}
struct usb_serial_jtag_driver_config_t { int tx_buffer_size, rx_buffer_size; };
inline int usb_serial_jtag_driver_install(const usb_serial_jtag_driver_config_t*) { return ESP_OK; }
inline void usb_serial_jtag_vfs_use_driver() {}
using wifi_mode_t = int;
constexpr int WIFI_AUTH_WPA2_PSK = 3, WIFI_PS_NONE = 0, WIFI_MODE_STA = 1, WIFI_MODE_AP = 2;
constexpr int WIFI_STORAGE_RAM = 1, WIFI_IF_AP = 1, WIFI_IF_STA = 0;
struct wifi_init_config_t { bool nvs_enable; };
#define WIFI_INIT_CONFIG_DEFAULT() {}
struct wifi_sta_config_t {
    std::uint8_t ssid[32], password[64];
    struct { int authmode; } threshold;
};
struct wifi_config_t {
    wifi_sta_config_t sta;
    struct { std::uint8_t ssid[32], password[64]; int ssid_len, authmode, channel, max_connection; } ap;
};
struct wifi_ap_record_t { unsigned primary; int rssi; };
struct wifi_scan_config_t { std::uint8_t* ssid; };
inline int nvs_flash_init() { return ESP_OK; }
inline int esp_netif_init() { return ESP_OK; }
inline int esp_event_loop_create_default() { return ESP_OK; }
inline int esp_netif_create_default_wifi_sta() { return 1; }
inline int esp_netif_create_default_wifi_ap() { return 2; }
inline int esp_netif_get_handle_from_ifkey(const char*) { return 2; }
inline int esp_netif_get_ip_info(int, esp_netif_ip_info_t*) { return ESP_FAIL; }
inline int esp_wifi_init(wifi_init_config_t*) { return ESP_OK; }
inline int esp_wifi_set_storage(int) { return ESP_OK; }
inline int esp_wifi_set_mode(int) { return ESP_OK; }
inline int esp_wifi_set_config(int, wifi_config_t*) { return ESP_OK; }
inline int esp_wifi_start() { return ESP_OK; }
inline int esp_wifi_scan_start(wifi_scan_config_t*, bool) { return ESP_OK; }
inline int esp_wifi_scan_get_ap_records(std::uint16_t*, wifi_ap_record_t*) { return ESP_FAIL; }
inline void esp_wifi_clear_ap_list() {}
inline int esp_wifi_set_ps(int) { return ESP_OK; }
inline int esp_wifi_set_max_tx_power(int) { return ESP_OK; }
inline int esp_wifi_sta_get_ap_info(wifi_ap_record_t*) { return ESP_FAIL; }
