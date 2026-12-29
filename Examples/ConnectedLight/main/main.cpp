#include "device.hpp"
#include "request.hpp"
#include <bench_wifi.h>
#include <outbound.hpp>

#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <cstdio>
#include <string_view>

namespace light {
namespace {
char name[9];

const char* owner(Source source) {
    switch (source) {
        case Source::web: return "web";
        case Source::ble: return "ble";
        default: return "idle";
    }
}

esp_err_t get_state(httpd_req_t* request) {
    const auto [s, lit] = observe();
    char text[320];
    const int n = std::snprintf(text, sizeof(text),
        "{\"peer\":\"%s\",\"owner\":\"%s\",\"session\":%u,\"current\":%d,\"percent\":%d,"
        "\"on\":%d,\"expiries\":%u,\"last_ms\":%u,\"drops\":%u,\"cutoffs\":%u,"
        "\"minimum\":%zu,\"http_stack\":%u}",
        name, owner(s.owner.source), s.owner.session, s.command.has_value(), s.percent(), lit,
        s.expiries, s.age_at_expiry, s.drops, s.cutoffs,
        heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    if (n < 0 || static_cast<std::size_t>(n) >= sizeof(text)) {
        return ESP_ERR_INVALID_SIZE;
    }
    httpd_resp_set_type(request, "application/json");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    return httpd_resp_send(request, text, n);
}

#if CONFIG_LIGHT_EXPERIMENT
esp_err_t get_timing(httpd_req_t* request) {
    const auto t = counters();
    char text[448];
    const int n = std::snprintf(text, sizeof(text),
        "{\"tick_gap_us\":%lld,\"ble_gap_us\":%lld,\"last_on_us\":%lld,\"longest_on_us\":%lld,"
        "\"edges\":%u,\"expired_on\":%u,\"expired_zero\":%u,\"web_cutoffs\":%u,\"ble_writes\":%u,"
        "\"lit_tick_us\":%lld,\"gap_at\":%u}",
        t.max_tick, t.max_gap, t.last_on, t.longest_on, t.edges, t.expired_on, t.expired_zero,
        t.web_cutoffs, t.writes, t.max_lit_tick, static_cast<unsigned>(t.gap_at));
    if (n < 0 || static_cast<std::size_t>(n) >= sizeof(text)) {
        return ESP_ERR_INVALID_SIZE;
    }
    httpd_resp_set_type(request, "application/json");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    return httpd_resp_send(request, text, n);
}
#endif

void start_http() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.stack_size = 6144;
    config.recv_wait_timeout = 2;
    config.send_wait_timeout = 2;
    config.lru_purge_enable = true;
    httpd_handle_t server{};
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    httpd_uri_t state{};
    state.uri = "/state";
    state.method = HTTP_GET;
    state.handler = get_state;
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &state));
#if CONFIG_LIGHT_EXPERIMENT
    state.uri = "/timing";
    state.handler = get_timing;
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &state));
#endif
}

std::string_view result(std::string_view line, unsigned session, Time received) {
    if (!line.starts_with("SET ")) {
        return "FORMAT";
    }
#if CONFIG_LIGHT_DESK_SIGN
    const auto request = parse_sign(line.substr(4), session);
    if (!request) {
        return request.error();
    }
#else
    const auto request = control::parse_request(line.substr(4));
    if (!request) {
        return "FORMAT";
    }
#endif
    const auto accepted = set({Source::web, session}, *request, received);
    if (accepted) {
        return "APPLIED";
    }
    switch (accepted.error()) {
        case control::Rejection::out_of_order: return "ORDER";
        case control::Rejection::out_of_range: return "RANGE";
        case control::Rejection::expired: return "EXPIRED";
        case control::Rejection::busy: return "BUSY";
        default: return "STALE";
    }
}

std::size_t message(unsigned session, std::string_view line, Time received, std::span<char> bytes) {
#if CONFIG_LIGHT_DESK_SIGN
    if (line == "SESSION") {
        const int n = std::snprintf(bytes.data(), bytes.size(), "SESSION %u", session);
        return n > 0 && static_cast<std::size_t>(n) < bytes.size() ? n : 0;
    }
#endif
    if (line == "STATUS") {
        const auto [s, lit] = observe();
        const int n = std::snprintf(bytes.data(), bytes.size(), "STATUS %s %u %d %d %d",
            owner(s.owner.source), s.owner.session, s.command.has_value(), s.percent(), lit);
        return n > 0 && static_cast<std::size_t>(n) < bytes.size() ? n : 0;
    }
    const auto reply = result(line, session, received);
    return reply.copy(bytes.data(), bytes.size());
}

}  // namespace

void run() {
    initialize_output();
    ESP_ERROR_CHECK(bench_wifi_init_station());
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
        [](void*, esp_event_base_t, int32_t, void*) { offline(); }, nullptr));
    esp_timer_handle_t timer{};

    esp_timer_create_args_t args{};
    args.callback = [](void*) { tick(); };
    args.name = "light";
    args.skip_unhandled_events = true;
    ESP_ERROR_CHECK(esp_timer_create(&args, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 5000));
    std::snprintf(name, sizeof(name), "%08x", static_cast<unsigned>(esp_random()));
    start_ble(name);
    // An attached USB reader can miss the first message after reset.
    ESP_ERROR_CHECK(bench_wifi_join([] { std::printf("LIGHT local peer=%s\n", name); }));
    start_http();
    std::printf("LIGHT ready peer=%s\n", name);
    outbound::run({
        .connected = [](unsigned session) { (void)connect({Source::web, session}); },
        .message = message,
        .disconnected = [](unsigned session) { disconnect({Source::web, session}); },
    });
}
}  // namespace light

extern "C" void app_main() { light::run(); }
