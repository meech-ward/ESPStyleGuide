#include "preview.hpp"
#include "camera.hpp"
#include "viewers.hpp"

#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/sockets.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <cstring>
#include <string_view>

namespace preview {
namespace {
constexpr auto header = 8u;
constexpr auto idle_us = 5'000'000;
constexpr auto send_budget_us = 50'000;
constexpr auto external = MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT;

// Two viewers and one connection that can receive a refusal. Status lives on
// another server. Even a connection that never requests a frame has a lease.
struct Connection {
    int socket{-1};
    std::int64_t last{};
};
std::array<Connection, Viewers::capacity + 1> links{};
Viewers viewers{header + camera::capacity};
httpd_handle_t server{};
Stats live{};
portMUX_TYPE guard = portMUX_INITIALIZER_UNLOCKED;
Stats published{};
std::atomic_bool inject_failure{};
std::atomic_bool scheduled{};

void publish() {
    live.active = viewers.active();
    live.stack_left = uxTaskGetStackHighWaterMark(nullptr);
    portENTER_CRITICAL(&guard);
    published = live;
    portEXIT_CRITICAL(&guard);
}

int send_all(httpd_handle_t, int socket, const char* data, std::size_t size, int) {
    const auto deadline = esp_timer_get_time() + send_budget_us;
    std::size_t sent{};
    while (sent < size && esp_timer_get_time() < deadline) {
        const auto n = send(socket, data + sent, size - sent, MSG_DONTWAIT);
        if (n > 0) {
            sent += static_cast<std::size_t>(n);
        } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            vTaskDelay(1);
        } else {
            return -1;
        }
    }
    return sent == size ? static_cast<int>(sent) : -1;
}

esp_err_t opened(httpd_handle_t handle, int socket) {
    const int yes = 1;
    if (setsockopt(socket, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes)) ||
        httpd_sess_set_send_override(handle, socket, send_all) != ESP_OK) {
        return ESP_FAIL;
    }
    for (auto& link : links) {
        if (link.socket < 0) {
            link = {socket, esp_timer_get_time()};
            ++live.connected;
            publish();
            return ESP_OK;
        }
    }
    return ESP_FAIL;
}

void closed(httpd_handle_t, int socket) {
    viewers.release(socket);
    for (auto& link : links) {
        if (link.socket == socket) {
            link = {};
            --live.connected;
        }
    }
    close(socket);
    publish();
}

void expire(void*) {
    const auto now = esp_timer_get_time();
    for (auto& link : links) {
        if (link.socket >= 0 && link.last && now - link.last >= idle_us) {
            // HTTPD still owns the descriptor. Its close callback gives the
            // lease back. Only this server task accesses the session table.
            shutdown(link.socket, SHUT_RDWR);
            link.last = 0;
            ++live.expired;
        }
    }
    publish();
    scheduled = false;
}

std::uint8_t* allocate(std::size_t size) {
    // Bench-only one-shot. Request an impossible size without filling the heap.
    if (inject_failure.exchange(false)) {
        size = heap_caps_get_total_size(external) + 1;
    }
    return static_cast<std::uint8_t*>(heap_caps_malloc(size, external));
}

esp_err_t reply(httpd_req_t* request, httpd_ws_type_t type, std::span<std::uint8_t> data) {
    httpd_ws_frame_t response{};
    response.type = type;
    response.payload = data.data();
    response.len = data.size();
    const auto start = esp_timer_get_time();
    const auto status = httpd_ws_send_frame(request, &response);
    const auto elapsed = static_cast<unsigned>(esp_timer_get_time() - start);
    live.max_send_us = std::max(live.max_send_us, elapsed);
    if (status != ESP_OK) {
        ++live.errors;
    } else if (type == HTTPD_WS_TYPE_BINARY) {
        ++live.sent;
    }
    publish();
    return status;
}

esp_err_t text(httpd_req_t* request, std::string_view message) {
    std::array<std::uint8_t, 12> data{};
    if (message.size() > data.size()) return ESP_ERR_INVALID_SIZE;
    std::memcpy(data.data(), message.data(), message.size());
    return reply(request, HTTPD_WS_TYPE_TEXT, {data.data(), message.size()});
}

esp_err_t request_frame(httpd_req_t* request) {
    std::array<std::uint8_t, 4> command{};
    httpd_ws_frame_t input{};
    input.payload = command.data();
    if (httpd_ws_recv_frame(request, &input, command.size()) != ESP_OK ||
        input.type != HTTPD_WS_TYPE_TEXT || !input.final || input.len != command.size() ||
        std::memcmp(command.data(), "NEXT", 4)) {
        return ESP_FAIL;
    }

    const int socket = httpd_req_to_sockfd(request);
    for (auto& link : links) {
        if (link.socket == socket) link.last = esp_timer_get_time();
    }
    const auto storage = viewers.acquire(socket, allocate);
    if (!storage) {
        if (storage.error() == Refusal::busy) {
            ++live.busy;
            return text(request, "BUSY");
        }
        ++live.denied;
        return text(request, "NO_MEMORY");
    }
    const auto frame = camera::copy(storage->subspan(header));
    if (!frame) {
        ++live.waiting;
        return text(request, "WAIT");
    }
    const std::uint32_t prefix[]{htonl(frame->sequence), htonl(frame->age_ms)};
    std::memcpy(storage->data(), prefix, sizeof(prefix));
    return reply(request, HTTPD_WS_TYPE_BINARY, storage->first(header + frame->bytes));
}
}  // namespace

esp_err_t start() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = 8131;
    config.ctrl_port = 32769;
    config.stack_size = 6144;
    config.max_open_sockets = links.size();
    config.lru_purge_enable = false;
    config.recv_wait_timeout = 1;
    config.open_fn = opened;
    config.close_fn = closed;
    if (const auto status = httpd_start(&server, &config); status != ESP_OK) {
        return status;
    }
    httpd_uri_t uri{};
    uri.uri = "/preview";
    uri.method = HTTP_GET;
    uri.handler = request_frame;
    uri.is_websocket = true;
    const auto status = httpd_register_uri_handler(server, &uri);
    if (status != ESP_OK) {
        httpd_stop(server);
        server = nullptr;
    }
    return status;
}

Stats stats() {
    portENTER_CRITICAL(&guard);
    const auto result = published;
    portEXIT_CRITICAL(&guard);
    return result;
}

void expire_idle() {
    if (server && !scheduled.exchange(true) && httpd_queue_work(server, expire, nullptr) != ESP_OK) {
        scheduled = false;
    }
}

void fail_next_allocation() {
    inject_failure = true;
}
}  // namespace preview
