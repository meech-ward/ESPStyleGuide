#include "bench_wifi.h"
#include "selection.hpp"

#include <driver/gpio.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_check.h>
#include <esp_event.h>
#include <esp_netif.h>
#include <esp_timer.h>
#include <esp_system.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/event_groups.h>
#include <freertos/task.h>
#include <lwip/sockets.h>
#include <nvs_flash.h>

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string_view>

namespace {
constexpr auto tag = "bench";
constexpr EventBits_t online = BIT0;
constexpr EventBits_t retry = BIT1;
EventGroupHandle_t events{};
bool ready_to_join{};  // Startup calls are sequential on app_main.
bench::Selection selection;

void clear_bytes(void* data, std::size_t count) {
    auto p = static_cast<volatile unsigned char*>(data);
    while (count--) {
        *p++ = 0;
    }
}

void on_event(void*, esp_event_base_t base, std::int32_t id, void* data) {
    // Only this default event loop callback touches associated. A queued
    // lease after a disconnect must not set online and cancel the retry.
    static bool associated{};
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_CONNECTED) {
        associated = true;
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP && associated) {
        const auto& lease = *static_cast<const ip_event_got_ip_t*>(data);
        std::printf("WIFI ip=" IPSTR "\n", IP2STR(&lease.ip_info.ip));
        xEventGroupSetBits(events, online);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        associated = false;
        selection.disconnected();
        const auto& loss = *static_cast<const wifi_event_sta_disconnected_t*>(data);
        xEventGroupClearBits(events, online);
        std::printf("WIFI disconnected reason=%u rssi=%d\n",
                    static_cast<unsigned>(loss.reason), loss.rssi);
        xEventGroupSetBits(events, retry);
    }
}

// A partial or oversized line never becomes a command.
struct Line {
    std::array<char, 104> bytes{};
    std::size_t used{};
    bool overflow{};

    bool poll(TickType_t wait) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, wait) != 1) {
            return false;
        }
        if (c == '\n') {
            if (overflow || used == 0) {
                reset();
                return false;
            }
            return true;
        }
        if (used == bytes.size() || c == '\r' || c == '\0') {
            overflow = true;
        } else {
            bytes[used++] = c;
        }
        return false;
    }

    std::string_view view() const { return {bytes.data(), used}; }
    void reset() {
        clear_bytes(bytes.data(), bytes.size());
        used = 0;
        overflow = false;
    }
};

bool parse(std::string_view line, wifi_sta_config_t& station) {
    if (!line.starts_with("JOIN ")) {
        return false;
    }
    line.remove_prefix(5);
    const auto split = line.find('\t');
    if (split == 0 || split > sizeof(station.ssid)) {
        return false;
    }
    const auto key = line.substr(split + 1);
    if (key.size() < 8 || key.size() >= sizeof(station.password)) {
        return false;
    }
    std::memcpy(station.ssid, line.data(), split);
    std::memcpy(station.password, key.data(), key.size());
    station.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    return true;
}

void provision(wifi_sta_config_t& station, void (*on_ready)() = nullptr) {
    const auto& app = *esp_app_get_description();
    Line line;
    std::int64_t next{};
    while (true) {
        if (esp_timer_get_time() >= next) {
            if (on_ready) {
                on_ready();
            }
            std::printf("WIFI READY target=%s app=%s elf=", CONFIG_IDF_TARGET, app.project_name);
            for (auto byte : app.app_elf_sha256) {
                std::printf("%02x", static_cast<unsigned>(byte));
            }
            std::putchar('\n');
            std::fflush(stdout);
            next = esp_timer_get_time() + 1'000'000;
        }
        if (line.poll(pdMS_TO_TICKS(100))) {
            const bool valid = parse(line.view(), station);
            line.reset();
            if (valid) {
                return;
            }
            std::puts("WIFI invalid provisioning line");
        }
    }
}

void station_task(void*) {
    Line line;
    std::int64_t reconnect_at{};
#if defined(BENCH_DROP_HOLD_MS) || defined(BENCH_OFFLINE_TRIAL)
    std::int64_t hold_until{};
#endif
    while (true) {
        const auto bits = xEventGroupClearBits(events, retry);
        if (bits & online) {
            reconnect_at = 0;
        } else if (bits & retry) {
            reconnect_at = esp_timer_get_time() + 1'000'000;
#if defined(BENCH_DROP_HOLD_MS) || defined(BENCH_OFFLINE_TRIAL)
            if (reconnect_at < hold_until) {
                reconnect_at = hold_until;
            }
#endif
        }
        if (reconnect_at && esp_timer_get_time() >= reconnect_at) {
            if (esp_wifi_connect() == ESP_OK) {
                reconnect_at = 0;
            } else {
                reconnect_at = esp_timer_get_time() + 2'000'000;
            }
        }
        if (line.poll(pdMS_TO_TICKS(100))) {
#ifdef BENCH_OFFLINE_TRIAL
            const bool extended = line.view() == "HOLD";
#else
            constexpr bool extended = false;
#endif
            if ((line.view() == "DROP" || extended) && (bits & online)) {
                const auto status = esp_wifi_disconnect();
#ifdef BENCH_OFFLINE_TRIAL
                if (extended && status == ESP_OK) {
                    hold_until = esp_timer_get_time() + 600'000'000;
                }
#elif defined(BENCH_DROP_HOLD_MS)
                // Delay only an intentional USB DROP. Keep the station task responsive.
                if (status == ESP_OK) {
                    hold_until = esp_timer_get_time() + BENCH_DROP_HOLD_MS * 1000LL;
                }
#endif
                std::printf("WIFI drop=%s\n", esp_err_to_name(status));
            } else if (line.view() == "LOWPOWER") {
                // Diagnostic cap for this boot, in quarter-dBm units.
                const auto status = esp_wifi_set_max_tx_power(34);
                std::printf("WIFI lowpower=%s\n", esp_err_to_name(status));
            } else if (line.view().starts_with("SOURCE ")) {
                in_addr address{};
                if (line.used < line.bytes.size() &&
                    inet_pton(AF_INET, line.bytes.data() + 7, &address) == 1) {
                    selection.select(address.s_addr);
                    std::puts("WIFI source=ok");
                } else {
                    std::puts("WIFI source=invalid");
                }
#ifdef ROOM_APPEND_TRACE
            } else if (line.view() == "STAMP") {
                std::printf("WIFI stamp_us=%lld\n", static_cast<long long>(esp_timer_get_time()));
#endif
            } else if (line.view() == "STATUS") {
                wifi_ap_record_t ap{};
                const auto status = esp_wifi_sta_get_ap_info(&ap);
                std::printf("WIFI status=%s rssi=%d heap=%u stack=%u\n", esp_err_to_name(status),
                            ap.rssi, static_cast<unsigned>(esp_get_free_heap_size()),
                            static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
            }
            line.reset();
        }
    }
}

// One diagnostic scan of the requested SSID only. Join even if the AP missed it.
void measure_link(std::uint8_t* ssid) {
    wifi_scan_config_t scan{};
    scan.ssid = ssid;
    const auto result = esp_wifi_scan_start(&scan, true);
    if (result != ESP_OK) {
        std::printf("WIFI scan_error=%d\n", result);
        return;
    }
    std::uint16_t count = 1;
    wifi_ap_record_t ap{};
    if (esp_wifi_scan_get_ap_records(&count, &ap) == ESP_OK && count) {
        std::printf("WIFI scan_channel=%u rssi=%d\n", static_cast<unsigned>(ap.primary), ap.rssi);
    } else {
        esp_wifi_clear_ap_list();
        std::puts("WIFI scan_empty");
    }
}
}  // namespace

std::uint32_t bench_wifi_source() {
    return selection.source();
}

bool bench_wifi_online() noexcept {
    return events && (xEventGroupGetBits(events) & online);
}

std::uint32_t bench_wifi_generation() noexcept {
    return selection.generation();
}

namespace {
esp_err_t init_radio(wifi_mode_t mode) {
    usb_serial_jtag_driver_config_t console{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_RETURN_ON_ERROR(usb_serial_jtag_driver_install(&console), tag, "USB");
    usb_serial_jtag_vfs_use_driver();
#if CONFIG_IDF_TARGET_ESP32C6
    // XIAO C6 onboard antenna.
    for (auto pin : {GPIO_NUM_3, GPIO_NUM_14}) {
        ESP_RETURN_ON_ERROR(gpio_set_level(pin, 0), tag, "antenna level");
        ESP_RETURN_ON_ERROR(gpio_set_direction(pin, GPIO_MODE_OUTPUT), tag, "antenna pin");
    }
#endif
    ESP_RETURN_ON_ERROR(nvs_flash_init(), tag, "NVS");
    ESP_RETURN_ON_ERROR(esp_netif_init(), tag, "netif");
    ESP_RETURN_ON_ERROR(esp_event_loop_create_default(), tag, "events");
    const auto interface = mode == WIFI_MODE_STA ? esp_netif_create_default_wifi_sta()
                                                 : esp_netif_create_default_wifi_ap();
    if (!interface) {
        return ESP_ERR_NO_MEM;
    }
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    init.nvs_enable = false;
    ESP_RETURN_ON_ERROR(esp_wifi_init(&init), tag, "init");
    ESP_RETURN_ON_ERROR(esp_wifi_set_storage(WIFI_STORAGE_RAM), tag, "RAM");
    return esp_wifi_set_mode(mode);
}
}  // namespace

esp_err_t bench_wifi_ap() {
    ESP_RETURN_ON_ERROR(init_radio(WIFI_MODE_AP), tag, "AP");
    wifi_sta_config_t input{};
    provision(input);
    wifi_config_t config{};
    auto& ap = config.ap;
    std::memcpy(ap.ssid, input.ssid, sizeof(ap.ssid));
    std::memcpy(ap.password, input.password, sizeof(ap.password));
    clear_bytes(&input, sizeof(input));
    ap.ssid_len = strnlen(reinterpret_cast<const char*>(ap.ssid), sizeof(ap.ssid));
    ap.authmode = WIFI_AUTH_WPA2_PSK;
    ap.channel = 1;
    ap.max_connection = 2;
    const auto configured = esp_wifi_set_config(WIFI_IF_AP, &config);
    clear_bytes(&config, sizeof(config));
    ESP_RETURN_ON_ERROR(configured, tag, "configure AP");
    ESP_RETURN_ON_ERROR(esp_wifi_start(), tag, "start AP");
    esp_netif_ip_info_t info{};
    ESP_RETURN_ON_ERROR(esp_netif_get_ip_info(esp_netif_get_handle_from_ifkey("WIFI_AP_DEF"), &info),
                        tag, "AP address");
    std::printf("WIFI ip=" IPSTR "\n", IP2STR(&info.ip));
    return ESP_OK;
}

esp_err_t bench_wifi_init_station() {
    if (events) {
        return ESP_ERR_INVALID_STATE;
    }
    events = xEventGroupCreate();
    if (!events) {
        return ESP_ERR_NO_MEM;
    }
    ESP_RETURN_ON_ERROR(init_radio(WIFI_MODE_STA), tag, "station");
    ESP_RETURN_ON_ERROR(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_CONNECTED,
                                                   on_event, nullptr), tag, "connect event");
    ESP_RETURN_ON_ERROR(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
                                                   on_event, nullptr), tag, "disconnect event");
    ESP_RETURN_ON_ERROR(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                                   on_event, nullptr), tag, "IP event");
    ready_to_join = true;
    return ESP_OK;
}

esp_err_t bench_wifi_join(void (*on_ready)()) {
    if (!ready_to_join) {
        return ESP_ERR_INVALID_STATE;
    }
    ready_to_join = false;
    wifi_config_t config{};
    provision(config.sta, on_ready);
    std::array<std::uint8_t, 33> ssid{};
    std::memcpy(ssid.data(), config.sta.ssid, sizeof(config.sta.ssid));
    const auto configured = esp_wifi_set_config(WIFI_IF_STA, &config);
    clear_bytes(&config, sizeof(config));
    ESP_RETURN_ON_ERROR(configured, tag, "configure");
    ESP_RETURN_ON_ERROR(esp_wifi_start(), tag, "start");
    measure_link(ssid.data());
    ESP_RETURN_ON_ERROR(esp_wifi_set_ps(WIFI_PS_NONE), tag, "test without power save");
    if (xTaskCreate(station_task, "bench_wifi", 4096, nullptr, 4, nullptr) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    ESP_RETURN_ON_ERROR(esp_wifi_connect(), tag, "join");
    xEventGroupWaitBits(events, online, pdFALSE, pdFALSE, portMAX_DELAY);
    return ESP_OK;
}

esp_err_t bench_wifi_start(void) {
    const auto initialized = bench_wifi_init_station();
    return initialized == ESP_OK ? bench_wifi_join() : initialized;
}
