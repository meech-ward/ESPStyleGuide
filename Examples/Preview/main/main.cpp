#include "camera.hpp"
#include "preview.hpp"
#include "subscriber.hpp"

#include <bench_wifi.h>
#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace {
constexpr unsigned internal = MALLOC_CAP_8BIT | MALLOC_CAP_INTERNAL;
constexpr unsigned external = MALLOC_CAP_8BIT | MALLOC_CAP_SPIRAM;
std::uint32_t boot;
esp_err_t ble_status;
esp_err_t preview_status;

esp_err_t status(httpd_req_t* request) {
    const auto video = camera::stats();
    const auto link = subscriber::stats();
    const auto viewers = preview::stats();
    char json[960];
    const auto n = std::snprintf(json, sizeof(json),
        "{\"boot\":\"%08" PRIx32 "\",\"ms\":%lld,\"camera\":%d,\"ble\":%d,\"preview\":%d,"
        "\"seq\":%lu,\"acquired\":%lu,\"returned\":%lu,\"camera_errors\":%lu,\"hold_us\":%lu,"
        "\"subs\":%lu,\"notifications\":%lu,\"sample\":%lu,\"drops\":%lu,"
        "\"connected\":%u,\"active\":%u,\"sent\":%u,\"busy\":%u,\"denied\":%u,\"waiting\":%u,"
        "\"send_errors\":%u,\"expired\":%u,\"max_send_us\":%u,"
        "\"internal\":%zu,\"minimum\":%zu,\"largest\":%zu,\"external\":%zu,"
        "\"camera_stack\":%lu,\"ble_stack\":%lu,\"preview_stack\":%u,\"status_stack\":%u}",
        boot, static_cast<long long>(esp_timer_get_time() / 1000), video.status, ble_status, preview_status,
        video.sequence, video.acquired, video.returned, video.errors, video.hold_us,
        link.subscriptions, link.notifications, link.sequence, link.drops,
        viewers.connected, viewers.active, viewers.sent, viewers.busy, viewers.denied, viewers.waiting,
        viewers.errors, viewers.expired, viewers.max_send_us, heap_caps_get_free_size(internal),
        heap_caps_get_minimum_free_size(internal), heap_caps_get_largest_free_block(internal),
        heap_caps_get_free_size(external), video.stack_left, link.stack_left,
        viewers.stack_left, static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    if (n < 0 || static_cast<std::size_t>(n) >= sizeof(json)) return httpd_resp_send_500(request);
    httpd_resp_set_type(request, "application/json");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    return httpd_resp_send(request, json, n);
}

esp_err_t command(httpd_req_t* request) {
    const std::string_view path{request->uri};
    if (path == "/fail") {
        preview::fail_next_allocation();
    } else {
        constexpr std::string_view watch = "/watch?";
        const auto tag = path.starts_with(watch) ? path.substr(watch.size()) : std::string_view{};
        const bool stop = path == "/stop";
        if (!stop && (tag.size() != 8 || tag.find_first_not_of("0123456789abcdef") != std::string_view::npos)) {
            return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "expected /watch? followed by 8 hex digits");
        }
        const bool queued = stop ? subscriber::stop() : subscriber::watch(tag);
        if (!queued) {
            if (const auto result = httpd_resp_set_status(request, "503 Service Unavailable"); result != ESP_OK) {
                return result;
            }
            return httpd_resp_sendstr(request, ble_status == ESP_OK ? "BUSY" : "BLE_UNAVAILABLE");
        }
    }
    // The command is queued. Observe its effect separately through /status.
    return httpd_resp_sendstr(request, "REQUESTED");
}

void start_control() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = 8130;
    config.max_open_sockets = 3;
    config.lru_purge_enable = true;
    config.stack_size = 6144;
    config.send_wait_timeout = 1;
    config.recv_wait_timeout = 1;
    httpd_handle_t server{};
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    for (const auto* path : {"/status", "/watch", "/stop", "/fail"}) {
        httpd_uri_t route{};
        route.uri = path;
        const auto read = std::string_view{path} == "/status";
        route.method = read ? HTTP_GET : HTTP_POST;
        route.handler = read ? status : command;
        ESP_ERROR_CHECK(httpd_register_uri_handler(server, &route));
    }
}
}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(bench_wifi_start());
    boot = esp_random();
    ble_status = subscriber::start();
    const auto camera_status = camera::start();
    preview_status = preview::start();
    start_control();
    std::printf("PREVIEW camera=%d ble=%d preview=%d\n", camera_status, ble_status, preview_status);
    while (true) {
        vTaskDelay(pdMS_TO_TICKS(250));
        preview::expire_idle();
    }
}
