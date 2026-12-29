#pragma once

// Only the synchronous calls Burst uses. Keep the GET-only fake's clock,
// but accept a PUT body and model a handle with multiple request paths.
#include <esp_timer.h>
#include <arpa/inet.h>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>

using esp_err_t = int;
constexpr int ESP_OK = 0, HTTP_TRANSPORT_OVER_SSL = 2, HTTP_METHOD_PUT = 4;
constexpr int MBEDTLS_ERR_X509_CERT_VERIFY_FAILED = -0x2700;
constexpr unsigned MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2;
#define ESP_ERROR_CHECK(expr) assert((expr) == ESP_OK)
inline auto heap_caps_get_free_size(unsigned) { return std::size_t{1}; }
inline auto heap_caps_get_minimum_free_size(unsigned) { return std::size_t{1}; }
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 1; }
inline unsigned pdMS_TO_TICKS(unsigned ms) { return ms / 10; }
inline int bench_wifi_init_station() { return ESP_OK; }
inline int bench_wifi_join() { return ESP_OK; }
inline bool bench_wifi_online() noexcept { return true; }
inline std::uint32_t bench_wifi_source() { return inet_addr("192.0.2.1"); }
extern "C" const char test_ca[] asm("_binary_test_ca_start") = "host test CA";

enum Event { HTTP_EVENT_ON_CONNECTED, HTTP_EVENT_HEADERS_SENT };
struct esp_http_client_event_t {
    Event event_id;
    void* user_data;
};
using Handler = esp_err_t (*)(esp_http_client_event_t*);
struct esp_http_client_config_t {
    const char *host, *path, *common_name, *cert_pem;
    int port, transport_type, method, timeout_ms;
    bool disable_auto_redirect;
    void* user_data;
    Handler event_handler;
};

namespace fake {
constexpr std::uint64_t boot = 0xfedcba9876543210ULL;
enum class Fault {
    none, path, certificate, retire_open, retire_reply, short_write, lost, conflict, busy, server_error, redirect,
    chunked, length, short_read, incomplete, wrong_seq, wrong_boot, peer_close, clear, cleanup
};

struct Run {
    Fault fault{};
    unsigned at{2}, remaining{1};
    unsigned generation{2};
    unsigned created{}, cleaned{}, writes{}, reads{}, clears{}, delays{};
};
inline Run run;

struct Http {
    void* context{};
    Handler handler{};
    bool live{}, header{}, connected{}, buffered{};
    Fault fault{};
    std::string body, reply;

    void prepare(const char* path) {
        assert(live && !buffered);
        // Each scripted retry follows a write whose receipt was lost.
        const unsigned seq = run.writes + 1 - run.delays;
        assert(path == "/samples/fedcba9876543210/" + std::to_string(seq));
        body = std::to_string(seq * 5000) + " " + std::to_string(seq + 400) + " 21000 42000\n";
        reply = "ACK fedcba9876543210 " + std::to_string(seq) + "\n";
        fault = Fault::none;
        if (seq == run.at && run.remaining) {
            fault = run.fault;
            --run.remaining;
        }
    }

    void notify(Event id) const {
        esp_http_client_event_t event{id, context};
        assert(handler(&event) == ESP_OK);
    }
};
inline Http http;
}  // namespace fake

using esp_http_client_handle_t = fake::Http*;
using fake::Fault;

inline void esp_fill_random(void* out, std::size_t size) {
    assert(size == sizeof(fake::boot));
    std::memcpy(out, &fake::boot, size);
}
inline std::uint32_t bench_wifi_generation() noexcept { return fake::run.generation; }
inline void vTaskDelay(unsigned ticks) {
    assert(!fake::http.live && ticks == 50 && !fake::run.delays);
    ++fake::run.delays;
}

inline fake::Http* esp_http_client_init(const esp_http_client_config_t* config) {
    using namespace std::literals;
    auto& h = fake::http;
    assert(config->host && config->path && config->common_name && config->event_handler && config->user_data);
    assert(!h.live && config->host == "192.0.2.1"sv && config->port == 8443);
    assert(config->common_name == "telemetry.test"sv && config->cert_pem == test_ca);
    assert(config->method == HTTP_METHOD_PUT && config->transport_type == HTTP_TRANSPORT_OVER_SSL);
    assert(config->disable_auto_redirect && config->timeout_ms == 3000);
    h = {};
    h.live = true;
    h.handler = config->event_handler;
    h.context = config->user_data;
    h.prepare(config->path);
    ++fake::run.created;
    return &h;
}
inline int esp_http_client_set_header(fake::Http* h, const char* name, const char* value) {
    using namespace std::literals;
    assert(name == "Content-Type"sv && value == "text/plain"sv);
    h->header = true;
    return ESP_OK;
}
inline int esp_http_client_set_url(fake::Http* h, const char* path) {
    assert(h->connected);
    h->prepare(path);
    return h->fault == Fault::path ? -1 : ESP_OK;
}
inline int esp_http_client_open(fake::Http* h, int length) {
    assert(h->live && h->header && !h->buffered && length == int(h->body.size()));
    ++clock_us;
    if (h->fault == Fault::certificate) {
        return -1;
    }
    if (!h->connected) {
        h->connected = true;
        h->notify(HTTP_EVENT_ON_CONNECTED);
    }
    h->notify(HTTP_EVENT_HEADERS_SENT);
    if (h->fault == Fault::retire_open) {
        fake::run.generation += 2;
    }
    return ESP_OK;
}
inline void esp_http_client_get_and_clear_last_tls_error(fake::Http*, int* tls, int* flags) {
    *tls = -MBEDTLS_ERR_X509_CERT_VERIFY_FAILED;
    *flags = 0;
}
inline int esp_http_client_write(fake::Http* h, const char* body, int size) {
    assert(h->live && h->connected && h->body == std::string_view(body, std::size_t(size)));
    ++fake::run.writes;
    return h->fault == Fault::short_write ? size - 1 : size;
}
inline std::int64_t esp_http_client_fetch_headers(fake::Http* h) {
    h->buffered = true;
    if (h->fault == Fault::busy || h->fault == Fault::conflict) {
        return 0; // The bench receiver sends an empty body for these errors.
    }
    return h->fault == Fault::lost ? -1 : std::int64_t(h->reply.size()) + (h->fault == Fault::length);
}
inline int esp_http_client_get_status_code(fake::Http* h) {
    switch (h->fault) {
    case Fault::lost: return 0;
    case Fault::conflict: return 409;
    case Fault::server_error: return 500;
    case Fault::busy: return 503;
    case Fault::redirect: return 307;
    default: return 200;
    }
}
inline bool esp_http_client_is_chunked_response(fake::Http* h) { return h->fault == Fault::chunked; }
inline int esp_http_client_read_response(fake::Http* h, char* reply, int size) {
    assert(h->buffered && size == int(h->reply.size()));
    ++fake::run.reads;
    std::memcpy(reply, h->reply.data(), size);
    switch (h->fault) {
    case Fault::wrong_boot: reply[4] = '0'; break;
    case Fault::wrong_seq: reply[size - 2] = '9'; break;
    case Fault::retire_reply: fake::run.generation += 2; break;
    case Fault::short_read: return size - 1;
    default: break;
    }
    return size;
}
inline bool esp_http_client_is_complete_data_received(fake::Http* h) { return h->fault != Fault::incomplete; }
inline bool esp_http_client_is_persistent_connection(fake::Http* h) { return h->fault != Fault::peer_close; }
inline int esp_http_client_clear_response_buffer(fake::Http* h) {
    assert(h->live && h->buffered);
    ++fake::run.clears;
    if (h->fault == Fault::clear) {
        return -1;
    }
    h->buffered = false;
    return ESP_OK;
}
inline int esp_http_client_cleanup(fake::Http* h) {
    assert(h->live);
    ++fake::run.cleaned;
    // Even on error, assert the caller never uses this handle again. This
    // cannot establish whether a real SDK freed all of its resources.
    h->live = false;
    return h->fault == Fault::cleanup ? -1 : ESP_OK;
}
