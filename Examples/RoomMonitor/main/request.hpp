#pragma once

#include "model.hpp"
#include "transfer.hpp"

#include <bench_wifi.h>
#include <esp_http_client.h>
#include <esp_timer.h>
#include <lwip/inet.h>
#include <lwip/sockets.h>
#include <mbedtls/x509.h>

#include <cinttypes>
#include <cstdio>
#include <expected>
#include <memory>
#include <string_view>
#include <type_traits>

extern "C" const char test_ca[] asm("_binary_test_ca_start");

namespace room::archive {

struct Job {
    std::uint64_t boot;
    Reading reading;
    std::uint32_t address;
    std::uint32_t generation;
#ifdef ROOM_RETRY_TRACE
    std::int64_t offered_us{esp_timer_get_time()};
#endif
};
static_assert(std::is_trivially_copyable_v<Job>);

struct Close {
    void operator()(esp_http_client_handle_t handle) const {
        esp_http_client_cleanup(handle);
    }
};
using Client = std::unique_ptr<std::remove_pointer_t<esp_http_client_handle_t>, Close>;

enum class Failure { setup, certificate, transport, busy, refused, bad_reply, retired };
using Result = std::expected<void, Failure>;

[[nodiscard]] inline bool current(const Job& job) {
    return job.generation == bench_wifi_generation();
}

[[nodiscard]] inline Result put(const Job& job) {
    const auto& r = job.reading;
    char path[48], body[64], expected[40], address[INET_ADDRSTRLEN];
    const int uri = std::snprintf(path, sizeof(path), "/samples/%016" PRIx64 "/%" PRIu32,
                                  job.boot, r.sequence);
    const int size = std::snprintf(body, sizeof(body), "%" PRIu64 " %u %d %u\n", r.time_ms,
                                   static_cast<unsigned>(r.ppm), r.temp_mc, r.rh_milli);
    const int ack = std::snprintf(expected, sizeof(expected), "ACK %016" PRIx64 " %" PRIu32 "\n",
                                  job.boot, r.sequence);
    if (uri <= 0 || uri >= int(sizeof(path)) || size <= 0 || size >= int(sizeof(body)) ||
        ack <= 0 || ack >= int(sizeof(expected)) ||
        !inet_ntop(AF_INET, &job.address, address, sizeof(address))) {
        return std::unexpected(Failure::setup);
    }

    esp_http_client_config_t config{};
    config.host = address;
    config.port = 8443;
    config.path = path;
    config.transport_type = HTTP_TRANSPORT_OVER_SSL;
    config.method = HTTP_METHOD_PUT;
    config.common_name = telemetry::server;
    config.cert_pem = test_ca;
    config.disable_auto_redirect = true;
    config.timeout_ms = 3000;
    Client client{esp_http_client_init(&config)};
    if (!client || esp_http_client_set_header(client.get(), "Content-Type", "text/plain") != ESP_OK) {
        return std::unexpected(Failure::setup);
    }
    if (esp_http_client_open(client.get(), size) != ESP_OK) {
        int tls{}, flags{};
        esp_http_client_get_and_clear_last_tls_error(client.get(), &tls, &flags);
        std::printf("ARCHIVE open tls=%d flags=%d\n", tls, flags);
        if (flags || tls == -MBEDTLS_ERR_X509_CERT_VERIFY_FAILED) {
            return std::unexpected(Failure::certificate);
        }
        return std::unexpected(Failure::transport);
    }
    // A destination can be retired during TLS setup. Never resolve a new address for a retry.
    if (!current(job)) {
        return std::unexpected(Failure::retired);
    }
    if (esp_http_client_write(client.get(), body, size) != size) {
        return std::unexpected(Failure::transport);
    }

    const auto length = esp_http_client_fetch_headers(client.get());
    const int status = esp_http_client_get_status_code(client.get());
    if (length < 0 || !status) {
        return std::unexpected(Failure::transport);
    }
    if (status == 503) {
        return std::unexpected(Failure::busy);
    }
    if (status != 200) {
        return std::unexpected(Failure::refused);
    }
    if (length != ack || esp_http_client_is_chunked_response(client.get())) {
        return std::unexpected(Failure::bad_reply);
    }
    char reply[sizeof(expected)];
    if (esp_http_client_read_response(client.get(), reply, ack) != ack ||
        !esp_http_client_is_complete_data_received(client.get())) {
        return std::unexpected(Failure::transport);
    }
    if (std::string_view{reply, static_cast<std::size_t>(ack)} != expected) {
        return std::unexpected(Failure::bad_reply);
    }
    return {};
}

inline const char* label(Result result) {
    if (result) {
        return "ack";
    }
    switch (result.error()) {
    case Failure::setup: return "setup";
    case Failure::certificate: return "certificate";
    case Failure::transport: return "transport";
    case Failure::busy: return "busy";
    case Failure::refused: return "refused";
    case Failure::bad_reply: return "bad_reply";
    case Failure::retired: return "retired";
    }
    return "unknown";
}

}  // namespace room::archive
