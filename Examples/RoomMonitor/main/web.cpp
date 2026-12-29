#include "web.hpp"
#include "archive.hpp"
#include "protocol.hpp"
#include "transport.hpp"

#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/sockets.h>

#include <array>
#include <cstdio>

extern "C" const char dashboard[] asm("_binary_dashboard_start");

namespace room {
namespace {

std::uint64_t now_ms() {
    return static_cast<std::uint64_t>(esp_timer_get_time() / 1000);
}

Service& owner(httpd_req_t* request) {
    return *static_cast<Service*>(request->user_ctx);
}

Metrics metrics() {
    const auto a = archive::stats();
    constexpr auto caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    return {unsigned(a.queued), unsigned(a.sent), unsigned(a.dropped), unsigned(a.failed),
            unsigned(a.retries), unsigned(heap_caps_get_free_size(caps)),
            unsigned(heap_caps_get_minimum_free_size(caps)),
            unsigned(uxTaskGetStackHighWaterMark(nullptr)), a.outbox};
}

esp_err_t send_http(httpd_req_t* request, const char* type, std::string_view body) {
    httpd_resp_set_type(request, type);
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    return httpd_resp_send(request, body.data(), body.size());
}

esp_err_t page(httpd_req_t* request) {
    return send_http(request, "text/html; charset=utf-8", dashboard);
}

esp_err_t latest(httpd_req_t* request) {
    char bytes[192];
    const auto state = owner(request).snapshot();
    const auto body = display(bytes, state, now_ms());
    return body ? send_http(request, "text/plain", *body) : ESP_ERR_INVALID_SIZE;
}

esp_err_t answer(httpd_req_t* request, Outcome result, bool websocket) {
    char bytes[640];
    const auto state = owner(request).snapshot();
    const auto body = json(bytes, state, now_ms(), result, metrics());
    if (!body) {
        return ESP_ERR_INVALID_SIZE;
    }
    if (!websocket) {
        return send_http(request, "application/json", *body);
    }
    httpd_ws_frame_t frame{};
    frame.type = HTTPD_WS_TYPE_TEXT;
    frame.payload = reinterpret_cast<std::uint8_t*>(bytes);
    frame.len = body->size();
    return httpd_ws_send_frame(request, &frame);
}

esp_err_t api(httpd_req_t* request) {
    return answer(request, Outcome::none, false);
}

// One request per complete text frame. No shared subscription queue and
// no retained request, descriptor or payload after this callback.
esp_err_t message(httpd_req_t* request) {
    const auto fd = httpd_req_to_sockfd(request);
    if (httpd_ws_get_fd_info(request->handle, fd) != HTTPD_WS_CLIENT_WEBSOCKET) {
        return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "WebSocket required");
    }
    std::array<std::uint8_t, 125> data{};
    httpd_ws_frame_t frame{};
    frame.payload = data.data();
    if (const auto status = httpd_ws_recv_frame(request, &frame, data.size()); status != ESP_OK) {
        return status;
    }
    if (frame.type == HTTPD_WS_TYPE_PONG) {
        return ESP_OK;
    }
    if (frame.type != HTTPD_WS_TYPE_TEXT || !frame.final || frame.len > data.size()) {
        return ESP_FAIL;
    }
    const std::string_view line{reinterpret_cast<const char*>(data.data()), frame.len};
    const auto began = esp_timer_get_time();
    const auto result = command(owner(request), line);
    if (line.starts_with("SET ")) {
        std::printf("WEB edit result=%s service_us=%lld\n", label(result),
                    static_cast<long long>(esp_timer_get_time() - began));
    }
    return answer(request, result, true);
}

int send_all(httpd_handle_t, int fd, const char* data, std::size_t size, int flags) {
    return control::send_complete(data, size, [=](const char* part, std::size_t left, bool retry) {
        return send(fd, part, left, retry ? flags | MSG_DONTWAIT : flags);
    });
}

}  // namespace

esp_err_t start_web(Service& service) {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.stack_size = 7168;
    config.max_open_sockets = 5;
    config.lru_purge_enable = true;
    config.recv_wait_timeout = 2;
    config.send_wait_timeout = 2;
    httpd_handle_t server{};
    if (const auto status = httpd_start(&server, &config); status != ESP_OK) {
        return status;
    }
    struct Route {
        const char* path;
        esp_err_t (*handler)(httpd_req_t*);
    };
    constexpr Route routes[] = {{"/", page}, {"/latest", latest}, {"/api", api}, {"/ws", message}};
    for (auto route : routes) {
        httpd_uri_t uri{};
        uri.uri = route.path;
        uri.method = HTTP_GET;
        uri.handler = route.handler;
        uri.user_ctx = &service;
        uri.is_websocket = route.handler == message;
        // HTTP already handles partial writes. Only WebSocket frames need
        // this override, so a large dashboard can use normal HTTP streaming.
        if (uri.is_websocket) {
            uri.ws_post_handshake_cb = [](httpd_req_t* request) {
                return httpd_sess_set_send_override(request->handle, httpd_req_to_sockfd(request), send_all);
            };
        }
        if (const auto status = httpd_register_uri_handler(server, &uri); status != ESP_OK) {
            httpd_stop(server);
            return status;
        }
    }
    return ESP_OK;
}

}  // namespace room
