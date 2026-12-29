#pragma once

#include "reading.hpp"

#include <esp_http_client.h>
#include <esp_timer.h>

namespace air {

struct FetchTiming {
    std::int64_t open_us{}, headers_us{}, body_us{};
    int status{};
};

[[nodiscard]] inline std::expected<Report, State> fetch(esp_http_client_handle_t client,
                                                       FetchTiming* timing = nullptr) {
    const auto start = timing ? esp_timer_get_time() : 0;
    const auto opened = esp_http_client_open(client, 0);
    if (timing) {
        timing->open_us = esp_timer_get_time() - start;
    }
    if (opened != ESP_OK) {
        return std::unexpected(State::offline);
    }

    char body[192];
    const auto length = esp_http_client_fetch_headers(client);
    const auto status = esp_http_client_get_status_code(client);
    if (timing) {
        timing->headers_us = esp_timer_get_time() - start - timing->open_us;
        timing->status = length < 0 ? 0 : status;
    }
    if (status != 200 || length < 0) {
        return std::unexpected(State::offline);
    }
    if (!length || length > static_cast<std::int64_t>(sizeof(body))) {
        return std::unexpected(State::invalid);
    }

    const int got = esp_http_client_read_response(client, body, static_cast<int>(length));
    const bool complete = got == length && esp_http_client_is_complete_data_received(client);
    if (timing) {
        timing->body_us = esp_timer_get_time() - start - timing->open_us - timing->headers_us;
    }
    if (!complete) {
        return std::unexpected(State::invalid);
    }
    return parse({body, static_cast<std::size_t>(got)});
}

[[nodiscard]] inline esp_err_t finish_fetch(esp_http_client_handle_t client, bool keep) {
    // Fetching headers can also cache response bytes, including an error
    // body. Closing the transport leaves those bytes on this handle.
    const auto closed = keep ? ESP_OK : esp_http_client_close(client);
    ESP_ERROR_CHECK(esp_http_client_clear_response_buffer(client));
    return closed;
}

}  // namespace air
