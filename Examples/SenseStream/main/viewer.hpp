#pragma once

#include <esp_http_server.h>

#include <cstddef>
#include <cstdint>

// The HTTP request is borrowed only during the current handler call.
struct Peer {
    int socket;
    httpd_req_t* ws{};
    [[nodiscard]] bool write(const void* data, std::size_t size) const;
};

enum class Response { ready, done, rejected };

[[nodiscard]] Response receive(Peer peer, std::uint8_t command);
void disconnect(int socket);
void serve_viewers();
