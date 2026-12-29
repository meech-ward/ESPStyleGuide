#pragma once
#include "esp_timer.h"
#include <cassert>
#include <cstring>
#include <string_view>

using esp_err_t = int;
constexpr int ESP_OK = 0;
#define ESP_ERROR_CHECK(expr) assert((expr) == ESP_OK)

enum Event { HTTP_EVENT_ON_CONNECTED, HTTP_EVENT_HEADERS_SENT };
struct esp_http_client_event_t {
    Event event_id;
    void* user_data;
};

struct Client {
    void* context;
    esp_err_t (*on_event)(esp_http_client_event_t*);
    bool connected{}, buffered{};
    unsigned calls{}, closes{}, clears{};
    bool fail_open{}, fail_headers{}, short_body{};
    bool persistent{true}, complete{true};
    int status{200};
    std::string_view body{"EMPTY error=0"};
};
using esp_http_client_handle_t = Client*;

inline esp_err_t esp_http_client_open(Client* c, int len) {
    assert(len == 0 && !c->buffered);
    ++c->calls;
    clock_us += 11;
    if (c->fail_open) {
        return -1;
    }
    if (!c->connected) {
        c->connected = true;
        esp_http_client_event_t connected{HTTP_EVENT_ON_CONNECTED, c->context};
        c->on_event(&connected);
    }
    esp_http_client_event_t sent{HTTP_EVENT_HEADERS_SENT, c->context};
    return c->on_event(&sent);
}
inline std::int64_t esp_http_client_fetch_headers(Client* c) {
    c->buffered = true;
    clock_us += 23;
    return c->fail_headers ? -1 : static_cast<std::int64_t>(c->body.size());
}
inline int esp_http_client_get_status_code(Client* c) {
    return c->status;
}
inline int esp_http_client_read_response(Client* c, char* out, int len) {
    assert(len == static_cast<int>(c->body.size()));
    clock_us += 7;
    std::memcpy(out, c->body.data(), len);
    return len - c->short_body;
}
inline bool esp_http_client_is_complete_data_received(Client* c) {
    return c->complete;
}
inline bool esp_http_client_is_persistent_connection(Client* c) {
    return c->persistent;
}
inline esp_err_t esp_http_client_close(Client* c) {
    ++c->closes;
    c->connected = false;
    return ESP_OK;
}
inline esp_err_t esp_http_client_clear_response_buffer(Client* c) {
    ++c->clears;
    c->buffered = false;
    return ESP_OK;
}
