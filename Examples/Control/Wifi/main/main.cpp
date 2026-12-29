#include "bench_wifi.h"
#include "commands.hpp"
#include "sample.hpp"
#include "transport.hpp"

#include <driver/gpio.h>
#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_http_server.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lwip/sockets.h>
#include <sdkconfig.h>

#if CONFIG_BT_NIMBLE_ENABLED
#include "ble_latest.hpp"
#endif

#include <array>
#include <cinttypes>
#include <cstdarg>
#include <cstdio>
#include <expected>
#include <mutex>
#include <new>

namespace {
using control::Time;
using namespace std::chrono_literals;
#if CONFIG_IDF_TARGET_ESP32C6
constexpr auto led = GPIO_NUM_15;
#elif CONFIG_IDF_TARGET_ESP32S3 && CONFIG_ESPTOOLPY_FLASHSIZE_16MB
constexpr auto led = GPIO_NUM_21;  // XIAO S3 Plus only. Leave the SD slot empty.
#else
#error "Select the 4 MB XIAO C6 or 16 MB XIAO S3 Plus profile."
#endif
#if CONFIG_CONTROL_USE_SCD4X
constexpr auto source = "scd4x";
#else
constexpr auto source = "generated";
#endif

Time now() { return Time{esp_timer_get_time() / 1000}; }

using Recorder = history::History<CONFIG_CONTROL_HISTORY_CAPACITY>;
Recorder recorder;
control::CommandGate commands;
TaskHandle_t sampler;
TaskHandle_t monitor;
char boot[17];

history::Latest snapshot() {
    const std::lock_guard lock{commands.mutex};
    return recorder.latest();
}

#if CONFIG_BT_NIMBLE_ENABLED
// Only this sampler changes the observation. Release the lock before sending.
void publish_snapshot() {
    const auto [item, error] = snapshot();
    ble_latest::update(item, error);
}
#endif

void publish(history::Reading reading) {
    {
        const std::lock_guard lock{commands.mutex};
        recorder.offer(reading);
    }
#if CONFIG_BT_NIMBLE_ENABLED
    publish_snapshot();
#endif
}

// HTTPD owns the dial and session objects. The monitor enforces the output
// deadline even if HTTPD is blocked reading a frame or sending a reply.
control::Control dial;
struct Session {
    unsigned network;
    unsigned connection;
    unsigned delivered{};
};
Session* owner{};

struct Output {
    control::Command command{};
    unsigned expirations{};
    Time last_expiry_age{};
    unsigned disconnected{};
};

Output output;

void apply(control::Command command) {
    ESP_ERROR_CHECK(gpio_set_level(led, command.percent == 0));
    output.command = command;
}

void release() {
    if (output.command.percent) {
        ++output.disconnected;
        apply({});
    }
}

void enforce_deadline(void*) {
    while (true) {
        vTaskDelay(1);
        const std::lock_guard lock{commands.mutex};
        if (!output.command.percent) {
            continue;
        }
        const auto time = now();
        if (output.command.at(time) == 0) {
            ++output.expirations;
            output.last_expiry_age = time - output.command.received;
            apply({});
        }
    }
}

void disconnect(void* context) {
    auto* session = static_cast<Session*>(context);
    if (owner == session) {
        dial.disconnect(session->connection);
        owner = nullptr;
        const std::lock_guard lock{commands.mutex};
        release();
    }
    delete session;
}

int send_response(httpd_handle_t, int socket, const char* data, std::size_t size, int flags) {
    return control::send_complete(data, size, [=](const char* part, std::size_t left, bool retry) {
        // A partial write can already have used the socket's full timeout.
        return send(socket, part, left, retry ? flags | MSG_DONTWAIT : flags);
    });
}

esp_err_t connected(httpd_req_t* request) {
    int enabled = 1;
    if (setsockopt(httpd_req_to_sockfd(request), IPPROTO_TCP, TCP_NODELAY, &enabled, sizeof(enabled))) {
        return ESP_FAIL;
    }
    auto* session = new (std::nothrow) Session{commands.generation(), dial.connect()};
    if (!session) {
        return ESP_ERR_NO_MEM;
    }
    request->sess_ctx = session;
    request->free_ctx = disconnect;
    owner = session;
    const std::lock_guard lock{commands.mutex};
    release();
    return ESP_OK;
}

[[gnu::format(printf, 2, 3)]]
esp_err_t reply(httpd_req_t* request, const char* format, ...) {
    char text[320];
    std::va_list args;
    va_start(args, format);
    const int length = std::vsnprintf(text, sizeof(text), format, args);
    va_end(args);
    if (length < 0 || static_cast<std::size_t>(length) >= sizeof(text)) {
        return ESP_ERR_INVALID_SIZE;
    }
    httpd_ws_frame_t frame{};
    frame.type = HTTPD_WS_TYPE_TEXT;
    frame.payload = reinterpret_cast<std::uint8_t*>(text);
    frame.len = static_cast<std::size_t>(length);
    return httpd_ws_send_frame(request, &frame);
}

esp_err_t set_led(httpd_req_t* request, Session& session, std::string_view args, Time received) {
    const auto command = control::parse_request(args);
    if (!command) {
        return reply(request, "INVALID");
    }

    std::expected<control::Command, control::Rejection> result;
    int pin{};
    const bool current = commands.commit(session.network, [&] {
        result = dial.request(session.connection, *command, received, now());
        if (result) {
            apply(*result);
            pin = gpio_get_level(led);
        }
    });
    if (!current) {
        return reply(request, "STALE");
    }
    if (!result) {
        switch (result.error()) {
            case control::Rejection::out_of_order: return reply(request, "ORDER");
            case control::Rejection::out_of_range: return reply(request, "RANGE");
            case control::Rejection::expired: return reply(request, "EXPIRED");
            default: return reply(request, "STALE");
        }
    }
    return reply(request, "APPLIED seq=%" PRIu32 " percent=%d pin=%d",
                 command->sequence, command->percent, pin);
}

esp_err_t get_state(httpd_req_t* request) {
    Output state;
    int pin;
    {
        const std::lock_guard lock{commands.mutex};
        state = output;
        pin = gpio_get_level(led);
    }
    return reply(request, "STATE percent=%d pin=%d expired=%u expiry_ms=%llu released=%u",
                 state.command.percent, pin, state.expirations,
                 static_cast<unsigned long long>(state.last_expiry_age.count()), state.disconnected);
}

esp_err_t history_command(httpd_req_t* request, Session& session, std::string_view line) {
    if (line == "PROGRESS") {
        Recorder::Progress p;
        {
            const std::lock_guard lock{commands.mutex};
            p = recorder.progress();
        }
        return reply(request, "PROGRESS first=%u requested=%u offered=%u pending=%u dropped=%u running=%d error=%d",
                     p.first, p.requested, p.offered, p.pending, p.dropped, p.running, p.error);
    }
    if (line == "READ") {
        std::optional<history::Sample> item;
        {
            const std::lock_guard lock{commands.mutex};
            item = recorder.front();
        }
        if (!item) {
            return reply(request, "EMPTY");
        }
        const auto& r = item->reading;
        session.delivered = item->sequence;
        return reply(request, "ITEM seq=%u ppm=%u temp_mc=%d rh_milli=%d time_ms=%" PRIu64,
                     item->sequence, r.ppm, r.temp_mc, r.rh_milli, r.time_ms);
    }
    unsigned value{};
    if (line.starts_with("ACK ") && control::integer(line.substr(4), value)) {
        bool removed{};
        const bool current = commands.commit(session.network, [&] {
            removed = value == session.delivered && recorder.acknowledge(value);
        });
        if (!current) {
            return reply(request, "STALE");
        }
        return reply(request, removed ? "REMOVED" : "MISMATCH");
    }
    if (line.starts_with("START ") && control::integer(line.substr(6), value)) {
        bool started{};
        const bool current = commands.commit(session.network, [&] {
            started = recorder.begin(value);
        });
        if (!current) {
            return reply(request, "STALE");
        }
        if (!started) {
            return reply(request, "REFUSED");
        }
        xTaskNotifyGive(sampler);
        return reply(request, "STARTED");
    }
    return reply(request, "INVALID");
}

esp_err_t message(httpd_req_t* request) {
    auto* session = static_cast<Session*>(request->sess_ctx);
    if (!session) {
        return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "WebSocket required");
    }
    std::array<std::uint8_t, 125> payload;
    httpd_ws_frame_t frame{};
    frame.payload = payload.data();
    const auto status = httpd_ws_recv_frame(request, &frame, payload.size());
    if (status != ESP_OK) {
        return status;
    }
    if (frame.type == HTTPD_WS_TYPE_PONG) {
        return ESP_OK;
    }
    if (frame.type != HTTPD_WS_TYPE_TEXT || !frame.final) {
        return ESP_FAIL;
    }
    const auto received = now();
    if (session != owner || session->network != commands.generation()) {
        return reply(request, "STALE");
    }
    const std::string_view line{reinterpret_cast<const char*>(payload.data()), frame.len};
    if (line.starts_with("SET ")) {
        return set_led(request, *session, line.substr(4), received);
    }
    if (line == "STATE") {
        return get_state(request);
    }
    if (line == "INFO") {
        constexpr auto ram = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
        return reply(request, "INFO boot=%s source=%s generation=%u heap=%zu min_heap=%zu largest=%zu "
                     "http_stack=%u sample_stack=%u monitor_stack=%u fifo_bytes=%zu capacity=%u",
                     boot, source, session->connection, heap_caps_get_free_size(ram),
                     heap_caps_get_minimum_free_size(ram), heap_caps_get_largest_free_block(ram),
                     static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
                     static_cast<unsigned>(uxTaskGetStackHighWaterMark(sampler)),
                     static_cast<unsigned>(uxTaskGetStackHighWaterMark(monitor)), sizeof(recorder),
                     static_cast<unsigned>(CONFIG_CONTROL_HISTORY_CAPACITY));
    }
    return history_command(request, *session, line);
}

// A display can read without taking control or consuming a recorder entry.
esp_err_t latest(httpd_req_t* request) {
    const auto [item, error] = snapshot();
    char text[192];
    int length{};
    if (item) {
        const auto& r = item->reading;
        const auto age = static_cast<std::uint64_t>(now().count()) - r.time_ms;
        length = std::snprintf(text, sizeof(text), "SAMPLE boot=%s seq=%u ppm=%u temp_mc=%d "
                              "rh_milli=%d age_ms=%" PRIu64 " error=%d",
                              boot, item->sequence, r.ppm, r.temp_mc, r.rh_milli, age, error);
    } else {
        length = std::snprintf(text, sizeof(text), "EMPTY error=%d", error);
    }
    if (length < 0 || static_cast<std::size_t>(length) >= sizeof(text)) {
        return ESP_ERR_INVALID_SIZE;
    }
    httpd_resp_set_type(request, "text/plain");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    return httpd_resp_send(request, text, length);
}

void start_server() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    // Protect the HTTP upgrade reply as well as subsequent WS frames.
    config.open_fn = [](httpd_handle_t server, int socket) {
        return httpd_sess_set_send_override(server, socket, send_response);
    };
    config.stack_size = 6144;
    config.max_open_sockets = 4;
    config.lru_purge_enable = true;
    config.recv_wait_timeout = 2;
    config.send_wait_timeout = 2;
    httpd_handle_t server{};
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    httpd_uri_t ws{};
    ws.uri = "/control";
    ws.method = HTTP_GET;
    ws.is_websocket = true;
    ws.ws_post_handshake_cb = connected;
    ws.handler = message;
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &ws));

    httpd_uri_t display{};
    display.uri = "/latest";
    display.method = HTTP_GET;
    display.handler = latest;
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &display));
}

}  // namespace

extern "C" void app_main() {
    ESP_ERROR_CHECK(gpio_set_level(led, 1));
    ESP_ERROR_CHECK(gpio_set_direction(led, GPIO_MODE_INPUT_OUTPUT));
    ESP_ERROR_CHECK(bench_wifi_start());
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
        [](void*, esp_event_base_t, std::int32_t, void*) { commands.disconnected(release); }, nullptr));
#if CONFIG_BT_NIMBLE_ENABLED
    auto nonce = esp_random();
    while (nonce == 0) {
        nonce = esp_random();
    }
    std::snprintf(boot, sizeof(boot), "%08" PRIx32 "%08" PRIx32, esp_random(), nonce);
    ble_latest::start(nonce);
#else
    std::snprintf(boot, sizeof(boot), "%08" PRIx32 "%08" PRIx32, esp_random(), esp_random());
#endif

    sampler = xTaskGetCurrentTaskHandle();
    if (xTaskCreate(enforce_deadline, "led_expiry", 3072, nullptr, 8, &monitor) != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }
    start_server();
    std::printf("CONTROL ready source=%s boot=%s\n", source, boot);
    while (true) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        unsigned count;
        {
            const std::lock_guard lock{commands.mutex};
            count = recorder.progress().requested;
        }
        const auto status = sample(count, publish);
        {
            const std::lock_guard lock{commands.mutex};
            recorder.finish(status);
        }
#if CONFIG_BT_NIMBLE_ENABLED
        if (status != ESP_OK) {
            publish_snapshot();
        }
#endif
    }
}
