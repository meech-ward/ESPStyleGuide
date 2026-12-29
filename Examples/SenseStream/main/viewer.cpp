#include "viewer.hpp"

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/sockets.h>

#include <cstdio>

namespace {
constexpr unsigned tcp_port = 8123;
constexpr unsigned ws_port = 8124;

[[nodiscard]] bool send_all(int socket, const void* data, std::size_t size) {
    const auto* cursor = static_cast<const std::uint8_t*>(data);
    const auto deadline = esp_timer_get_time() + 2'000'000;
    while (size && esp_timer_get_time() < deadline) {
        const auto sent = send(socket, cursor, size, 0);
        if (sent <= 0) {
            return false;
        }
        cursor += sent;
        size -= sent;
    }
    return size == 0;
}

[[nodiscard]] bool configure(int socket) {
    const int yes = 1;
    return setsockopt(socket, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes)) == 0;
}

// A positive short write must not be reported to IDF as a complete frame.
int send_ws(httpd_handle_t, int socket, const char* data, std::size_t size, int) {
    return send_all(socket, data, size) ? static_cast<int>(size) : -1;
}

esp_err_t open_ws(httpd_handle_t server, int socket) {
    return configure(socket) ? httpd_sess_set_send_override(server, socket, send_ws) : ESP_FAIL;
}

void close_ws(httpd_handle_t, int socket) {
    disconnect(socket);
    close(socket);
}

esp_err_t websocket(httpd_req_t* request) {
    std::uint8_t command{};
    httpd_ws_frame_t frame{};
    frame.payload = &command;
    if (httpd_ws_recv_frame(request, &frame, 1) != ESP_OK ||
        frame.len != 1 || !frame.final || frame.type != HTTPD_WS_TYPE_BINARY) {
        return ESP_FAIL;
    }
    const auto reply = receive({httpd_req_to_sockfd(request), request}, command);
    if (reply == Response::done) {
        httpd_ws_frame_t end{};
        end.type = HTTPD_WS_TYPE_CLOSE;
        return httpd_ws_send_frame(request, &end);
    }
    return reply == Response::ready ? ESP_OK : ESP_FAIL;
}

void start_websocket() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = ws_port;
    config.max_open_sockets = 2;
    config.lru_purge_enable = true;
    config.stack_size = 8192;
    config.send_wait_timeout = 1;
    config.recv_wait_timeout = 2;
    config.open_fn = open_ws;
    config.close_fn = close_ws;
    httpd_handle_t server{};
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    httpd_uri_t uri{};
    uri.uri = "/stream";
    uri.method = HTTP_GET;
    uri.handler = websocket;
    uri.is_websocket = true;
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &uri));
}

void serve_tcp(int socket) {
    const struct timeval receive_timeout{4, 0};
    const struct timeval send_timeout{1, 0};
    if (!configure(socket) ||
        setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &receive_timeout, sizeof(receive_timeout)) ||
        setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &send_timeout, sizeof(send_timeout))) {
        return;
    }
    std::uint8_t command{};
    while (recv(socket, &command, 1, 0) == 1 && receive({socket}, command) == Response::ready) {
        // Each input byte starts a session or grants its next batch.
    }
    disconnect(socket);
}

void listen_for_viewer(int server) {
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(tcp_port);
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    const int yes = 1;
    if (setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) ||
        bind(server, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) ||
        listen(server, 1)) {
        return;
    }
    std::printf("STREAM port=%u ws=%u\n", tcp_port, ws_port);
    while (true) {
        const auto peer = accept(server, nullptr, nullptr);
        if (peer < 0) {
            return;
        }
        serve_tcp(peer);
        close(peer);
    }
}
}  // namespace

bool Peer::write(const void* data, std::size_t size) const {
    if (!ws) {
        return send_all(socket, data, size);
    }
    httpd_ws_frame_t frame{};
    frame.type = HTTPD_WS_TYPE_BINARY;
    // The synchronous sender reads the payload. The SDK's shared send/receive
    // descriptor uses a mutable pointer for receive buffers.
    frame.payload = static_cast<std::uint8_t*>(const_cast<void*>(data));
    frame.len = size;
    return httpd_ws_send_frame(ws, &frame) == ESP_OK;
}

void serve_viewers() {
    start_websocket();
    while (true) {
        const auto server = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (server >= 0) {
            listen_for_viewer(server);
            close(server);
        }
        std::puts("STREAM restarting listener");
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
