#include "request.hpp"

#include <esp_heap_caps.h>
#include <esp_random.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace {
using namespace room::archive;

struct Route {
    std::uint32_t address;
    std::uint32_t generation;

    [[nodiscard]] bool active() const {
        return address && !(generation & 1u) && bench_wifi_online() &&
               address == bench_wifi_source() && generation == bench_wifi_generation();
    }
};

// Owned by one task on one immutable route. Only a successful, fully consumed
// reply can retain the connection for the next PUT in this block.
class Block {
public:
    explicit Block(Route route) : route_(route) {}
    Block(const Block&) = delete;
    Block& operator=(const Block&) = delete;

    [[nodiscard]] Result send(std::uint64_t boot, unsigned seq, bool keep) {
        connected_ = 0;
        auto result = exchange(boot, seq);
        if (!route_.active()) {
            result = std::unexpected(Failure::retired);
        }
        if (!result || !keep || !esp_http_client_is_persistent_connection(client_.get()) ||
            esp_http_client_clear_response_buffer(client_.get()) != ESP_OK) {
            client_.reset();
        }
        return result;
    }

    [[nodiscard]] bool retained() const { return bool(client_); }
    [[nodiscard]] unsigned connections() const { return connected_; }

private:
    const Route route_;
    unsigned connected_{};
    Client client_;

    [[nodiscard]] bool prepare(const char* path) {
        if (client_) {
            // A relative path retains the host, TLS transport and nondefault port.
            return esp_http_client_set_url(client_.get(), path) == ESP_OK;
        }
        char address[INET_ADDRSTRLEN];
        if (!inet_ntop(AF_INET, &route_.address, address, sizeof(address))) {
            return false;
        }
        esp_http_client_config_t config{};
        config.host = address;
        config.port = 8443;
        config.transport_type = HTTP_TRANSPORT_OVER_SSL;
        config.path = path;
        config.method = HTTP_METHOD_PUT;
        config.common_name = telemetry::server;
        config.cert_pem = test_ca;
        config.disable_auto_redirect = true;
        config.timeout_ms = 3000;
        config.user_data = this;
        config.event_handler = [](esp_http_client_event_t* event) -> esp_err_t {
            if (event->event_id == HTTP_EVENT_ON_CONNECTED) {
                ++static_cast<Block*>(event->user_data)->connected_;
            }
            return ESP_OK;
        };
        client_.reset(esp_http_client_init(&config));
        return client_ && esp_http_client_set_header(client_.get(), "Content-Type", "text/plain") == ESP_OK;
    }

    [[nodiscard]] Result exchange(std::uint64_t boot, unsigned seq) {
        if (!route_.active()) {
            return std::unexpected(Failure::retired);
        }
        char path[48], body[64], expected[40];
        const int uri = std::snprintf(path, sizeof(path), "/samples/%016" PRIx64 "/%u", boot, seq);
        const int size = std::snprintf(body, sizeof(body), "%u %u 21000 42000\n", 5000 * seq, 400 + seq);
        const int ack = std::snprintf(expected, sizeof(expected), "ACK %016" PRIx64 " %u\n", boot, seq);
        if (uri <= 0 || uri >= int(sizeof(path)) || size <= 0 || size >= int(sizeof(body)) ||
            ack <= 0 || ack >= int(sizeof(expected)) || !prepare(path)) {
            return std::unexpected(Failure::setup);
        }
        auto client = client_.get();
        if (esp_http_client_open(client, size) != ESP_OK) {
            int tls{}, flags{};
            esp_http_client_get_and_clear_last_tls_error(client, &tls, &flags);
            if (flags || tls == -MBEDTLS_ERR_X509_CERT_VERIFY_FAILED) {
                return std::unexpected(Failure::certificate);
            }
            return std::unexpected(Failure::transport);
        }
        if (!route_.active()) {
            return std::unexpected(Failure::retired);
        }
        if (esp_http_client_write(client, body, size) != size) {
            return std::unexpected(Failure::transport);
        }
        const auto length = esp_http_client_fetch_headers(client);
        const auto status = esp_http_client_get_status_code(client);
        if (length < 0 || !status) {
            return std::unexpected(Failure::transport);
        }
        if (status != 200) {
            return std::unexpected(Failure::refused);
        }
        if (length != ack || esp_http_client_is_chunked_response(client)) {
            return std::unexpected(Failure::bad_reply);
        }
        char reply[sizeof(expected)];
        if (esp_http_client_read_response(client, reply, ack) != ack ||
            !esp_http_client_is_complete_data_received(client)) {
            return std::unexpected(Failure::transport);
        }
        if (std::string_view{reply, static_cast<std::size_t>(ack)} != expected) {
            return std::unexpected(Failure::bad_reply);
        }
        return {};
    }
};

bool exercise(Route route, std::uint64_t boot) {
    constexpr unsigned group = 12;
    std::printf("BURST boot=%016" PRIx64 " groups=16 size=12\n", boot);
    for (unsigned i = 0; i < 16; ++i) {
        Block block{route};
        const bool reuse = i % 4 == 1 || i % 4 == 2;
        for (unsigned n = 1; n <= group; ++n) {
            const auto seq = i * group + n;
            for (unsigned attempt = 1; ; ++attempt) {
                const bool carried = block.retained();
                const auto start = esp_timer_get_time();
                const auto result = block.send(boot, seq, reuse && n < group);
                const auto us = esp_timer_get_time() - start;
                constexpr auto caps = MALLOC_CAP_8BIT | MALLOC_CAP_INTERNAL;
                std::printf("PUT seq=%u attempt=%u mode=%s carried=%d connects=%u kept=%d result=%s"
                            " us=%" PRId64 " heap=%zu low=%zu stack=%u\n",
                            seq, attempt, reuse ? "reuse" : "fresh", carried, block.connections(),
                            block.retained(), label(result), us, heap_caps_get_free_size(caps),
                            heap_caps_get_minimum_free_size(caps),
                            static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
                if (result) {
                    break;
                }
                if (result.error() != Failure::transport || attempt >= 2) {
                    return false;
                }
                vTaskDelay(pdMS_TO_TICKS(500));
            }
        }
    }
    return true;
}
}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(bench_wifi_init_station());
    telemetry::sync_clock();
    ESP_ERROR_CHECK(bench_wifi_join());
    for (;;) {
        const auto generation = bench_wifi_generation();
        const Route route{bench_wifi_source(), generation};
        if (route.active()) {
            std::uint64_t boot{};
            esp_fill_random(&boot, sizeof(boot));
            std::puts(boot && exercise(route, boot) ? "BURST PASS" : "BURST FAIL");
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}
