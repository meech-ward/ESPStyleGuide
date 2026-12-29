#include "transfer.hpp"

#include <driver/usb_serial_jtag.h>
#include <esp_http_client.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <mbedtls/x509.h>
#include <sdkconfig.h>
#include <sys/time.h>

#include <array>
#include <cstdio>
#include <memory>
#include <type_traits>

#if !CONFIG_MBEDTLS_HAVE_TIME_DATE || !CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS || CONFIG_ESP_TLS_INSECURE
#error "The sample requires HTTPS with certificate and time checks"
#endif

extern "C" const char test_ca[] asm("_binary_test_ca_start");

namespace telemetry {

// This task has exclusive USB input until bench_wifi_join() takes over.
void sync_clock() {
    std::array<char, 16> input{};
    std::size_t size{};
    std::int64_t next{};
    for (;;) {
        if (esp_timer_get_time() >= next) {
            std::puts("TIME READY");
            std::fflush(stdout);
            next = esp_timer_get_time() + 1'000'000;
        }
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, pdMS_TO_TICKS(100)) != 1) {
            continue;
        }
        if (c != '\n') {
            if (size < input.size()) {
                input[size] = c;
            }
            if (size <= input.size()) {
                ++size;  // One extra byte marks an oversized line until newline.
            }
            continue;
        }
        if (size == 0) {
            continue;  // The bench console sends a newline before each command.
        }
        if (size == input.size()) {
            if (const auto value = clock_seconds({input.data(), size})) {
                const timeval tv{.tv_sec = static_cast<time_t>(*value), .tv_usec = 0};
                if (settimeofday(&tv, nullptr) == 0) {
                    std::puts("TIME OK");
                    std::fflush(stdout);
                    return;
                }
            }
        }
        size = 0;
        std::puts("TIME invalid");
    }
}

struct Cleanup {
    void operator()(esp_http_client_handle_t handle) const { esp_http_client_cleanup(handle); }
};
using Client = std::unique_ptr<std::remove_pointer_t<esp_http_client_handle_t>, Cleanup>;

Result put(const char* address, const char* expected_name, Reading reading, Trace& trace) {
    char path[32], body[32], expected[24];
    const int n = std::snprintf(path, sizeof(path), "/samples/%u", reading.sequence);
    const int count = std::snprintf(body, sizeof(body), "%u %u\n", reading.sequence, reading.value);
    const int ack = std::snprintf(expected, sizeof(expected), "ACK %u\n", reading.sequence);
    if (n <= 0 || n >= int(sizeof(path)) || count <= 0 || count >= int(sizeof(body)) ||
        ack <= 0 || ack >= int(sizeof(expected))) {
        return std::unexpected(Failure::setup);
    }

    esp_http_client_config_t config{};
    config.host = address;
    config.port = 8443;
    config.path = path;
    config.transport_type = HTTP_TRANSPORT_OVER_SSL;
    config.method = HTTP_METHOD_PUT;
    config.common_name = expected_name;
    config.cert_pem = test_ca;
    config.disable_auto_redirect = true;
    config.timeout_ms = 3000;
    Client client{esp_http_client_init(&config)};
    if (!client || esp_http_client_set_header(client.get(), "Content-Type", "text/plain") != ESP_OK) {
        return std::unexpected(Failure::setup);
    }
    if (esp_http_client_open(client.get(), count) != ESP_OK) {
        esp_http_client_get_and_clear_last_tls_error(client.get(), &trace.tls, &trace.flags);
        // ESP-TLS stores the magnitude of the handshake error. The SDK may
        // return no verification flags when it did not retain a peer certificate.
        if (trace.tls == -MBEDTLS_ERR_X509_CERT_VERIFY_FAILED) {
            return std::unexpected(Failure::certificate);
        }
        return std::unexpected(Failure::open);
    }
    if (esp_http_client_write(client.get(), body, count) != count) {
        return std::unexpected(Failure::write);
    }

    const auto length = esp_http_client_fetch_headers(client.get());
    if (length < 0) {
        trace.header_error = length;
        return std::unexpected(length == -ESP_ERR_HTTP_EAGAIN ? Failure::timeout : Failure::headers);
    }
    trace.length = length;
    trace.status = esp_http_client_get_status_code(client.get());
    if (auto valid = response(trace.status, trace.length, esp_http_client_is_chunked_response(client.get()));
        !valid) {
        return valid;
    }
    char reply[16];
    const int received = esp_http_client_read_response(client.get(), reply, static_cast<int>(trace.length));
    if (received != trace.length || !esp_http_client_is_complete_data_received(client.get()) ||
        std::string_view{reply, static_cast<std::size_t>(received)} != expected) {
        return std::unexpected(Failure::reply);
    }
    return {};
}

const char* label(Result result) {
    if (result) {
        return "ack";
    }
    switch (result.error()) {
    case Failure::setup: return "setup";
    case Failure::open: return "open";
    case Failure::certificate: return "certificate";
    case Failure::write: return "write";
    case Failure::headers: return "headers";
    case Failure::busy: return "busy";
    case Failure::timeout: return "timeout";
    case Failure::size: return "size";
    case Failure::status: return "status";
    case Failure::reply: return "reply";
    }
    return "unknown";
}

}  // namespace telemetry
