#include "receiver.hpp"

#include <driver/uart.h>
#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <array>
#include <cstdio>
#include <optional>

namespace {
constexpr auto port = UART_NUM_1;
// The L76K carrier connects TX to XIAO D7 on both targets.
#if CONFIG_IDF_TARGET_ESP32C6
constexpr int rx_pin = 17;
#elif CONFIG_IDF_TARGET_ESP32S3
constexpr int rx_pin = 44;
#else
#error Unsupported XIAO target
#endif
constexpr int baud = 9600;

const char* label(gnss::State state) {
    switch (state) {
        case gnss::State::waiting: return "waiting";
        case gnss::State::no_fix: return "no_fix";
        case gnss::State::estimated: return "estimated";
        case gnss::State::fix: return "fix";
        case gnss::State::timeout: return "timeout";
    }
    return "unknown";
}

std::int64_t clock_ms() {
    return esp_timer_get_time() / 1'000;
}

QueueHandle_t open_receiver() {
    uart_config_t config{};
    config.baud_rate = baud;
    config.data_bits = UART_DATA_8_BITS;
    config.parity = UART_PARITY_DISABLE;
    config.stop_bits = UART_STOP_BITS_1;
    config.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    config.source_clk = UART_SCLK_DEFAULT;
    QueueHandle_t events{};
    ESP_ERROR_CHECK(uart_driver_install(port, 2048, 0, 32, &events, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &config));
    ESP_ERROR_CHECK(uart_set_pin(port, UART_PIN_NO_CHANGE, rx_pin, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    return events;
}

bool uart_error(QueueHandle_t events) {
    bool failed{};
    uart_event_t event{};
    while (xQueueReceive(events, &event, 0) == pdTRUE) {
        if (event.type != UART_DATA) {
            failed = true;
        }
    }
    return failed;
}
}  // namespace

extern "C" void app_main() {
    const auto events = open_receiver();
    std::array<char, 256> bytes{};
    unsigned received{};
    unsigned errors{};
    auto last_read_ms = clock_ms();
    auto next_log_ms = last_read_ms;
    gnss::Receiver receiver{last_read_ms};
    gnss::State previous = gnss::State::waiting;
#ifdef GNSS_GAP
    std::optional<std::int64_t> pause_end_ms;
    bool resumed{};
#endif
    std::printf("GNSS ready rx=%d baud=%d elf=", rx_pin, baud);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::puts("");

    for (;;) {
        const int read = uart_read_bytes(port, bytes.data(), bytes.size(), pdMS_TO_TICKS(50));
        const auto now_ms = clock_ms();
        const bool stalled = now_ms - last_read_ms >= gnss::Receiver::timeout_ms;
        last_read_ms = now_ms;
        bool discard = false;
        bool restart = uart_error(events) || read < 0 || stalled;
        if (restart) {
            ++errors;
        } else {
            received += static_cast<unsigned>(read);
        }
#ifdef GNSS_GAP
        // Drain the UART during the test so old reports cannot count as recovery.
        if (!resumed && !pause_end_ms && receiver.counts().reports >= 5) {
            pause_end_ms = now_ms + 4'500;
            next_log_ms = now_ms;
            std::puts("GNSS gap begin");
        }
        if (pause_end_ms) {
            discard = true;
            if (now_ms >= *pause_end_ms) {
                pause_end_ms.reset();
                resumed = true;
                restart = true;
                std::puts("GNSS gap end");
            }
        }
#endif
        if (restart) {
            ESP_ERROR_CHECK(uart_flush_input(port));
            receiver = gnss::Receiver{now_ms};
            next_log_ms = now_ms;
        } else if (!discard) {
            receiver.feed({bytes.data(), static_cast<std::size_t>(read)}, now_ms);
        }

        const auto state = receiver.state(now_ms);
        if (state != previous || now_ms >= next_log_ms) {
            const auto counts = receiver.counts();
            std::printf("GNSS ms=%lld state=%s bytes=%u errors=%u reports=%u fixes=%u repeats=%u "
                        "rejected=%u other=%u stack=%u\n",
                        static_cast<long long>(now_ms), label(state), received, errors, counts.reports,
                        counts.fixes, counts.repeats, counts.rejected, counts.other,
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
            std::fflush(stdout);
            previous = state;
            next_log_ms = now_ms + 1'000;
        }
    }
}
