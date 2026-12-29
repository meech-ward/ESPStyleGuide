#include "receiver.hpp"

#include <driver/uart.h>
#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <array>
#include <cstdio>
#include <expected>

namespace {
constexpr auto port = UART_NUM_1;
constexpr int rx_pin = 44;
constexpr int baud = 9600;
constexpr int queue_size = 96;

long long clock_ms() {
    return esp_timer_get_time() / 1'000;
}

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

QueueHandle_t open_receiver(int capacity) {
    uart_config_t config{};
    config.baud_rate = baud;
    config.data_bits = UART_DATA_8_BITS;
    config.parity = UART_PARITY_DISABLE;
    config.stop_bits = UART_STOP_BITS_1;
    config.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    config.source_clk = UART_SCLK_DEFAULT;
    QueueHandle_t queue{};
    ESP_ERROR_CHECK(uart_driver_install(port, capacity, 0, queue_size, &queue, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &config));
    ESP_ERROR_CHECK(uart_set_pin(port, UART_PIN_NO_CHANGE, rx_pin, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    return queue;
}

struct Events {
    unsigned full{};
    unsigned overflow{};
    unsigned other{};

    [[nodiscard]] bool failed() const { return full || overflow || other; }
};

Events drain(QueueHandle_t queue) {
    Events result{};
    uart_event_t event{};
    // Take one snapshot. New events stay queued for the next read.
    for (auto remaining = uxQueueMessagesWaiting(queue); remaining; --remaining) {
        if (xQueueReceive(queue, &event, 0) != pdTRUE) {
            ++result.other;
            break;
        }
        switch (event.type) {
            case UART_DATA: break;
            case UART_BUFFER_FULL: ++result.full; break;
            case UART_FIFO_OVF: ++result.overflow; break;
            default: ++result.other; break;
        }
    }
    return result;
}

using Result = std::expected<void, const char*>;

[[nodiscard]] Result collect(QueueHandle_t queue, gnss::Receiver& receiver, unsigned goal,
                             long long deadline_ms) {
    std::array<char, 256> bytes{};
    auto previous = clock_ms();
    while (receiver.counts().reports < goal) {
        const auto read = uart_read_bytes(port, bytes.data(), bytes.size(), pdMS_TO_TICKS(50));
        const auto now = clock_ms();
        if (now >= deadline_ms) {
            return std::unexpected("deadline");
        }
        if (read < 0 || drain(queue).failed() || now - previous >= gnss::Receiver::timeout_ms) {
            return std::unexpected("input");
        }
        receiver.feed({bytes.data(), static_cast<std::size_t>(read)}, now);
        previous = now;
    }
    return {};
}

[[nodiscard]] Result trial(QueueHandle_t queue, int capacity) {
    const auto start = clock_ms();
    gnss::Receiver receiver{start};
    if (const auto result = collect(queue, receiver, 3, start + 10'000); !result) {
        return result;
    }
    const auto paused = clock_ms();
    const auto before = receiver.state(paused);
    // No reads or event draining. The GNSS module and UART ISR continue running.
    vTaskDelay(pdMS_TO_TICKS(5'000) + 1);
    const auto resumed = clock_ms();
    const auto expired = receiver.state(resumed);
    std::size_t buffered{};
    if (uart_get_buffered_data_len(port, &buffered) != ESP_OK) {
        return std::unexpected("buffered");
    }
    const auto events = drain(queue);
    std::printf("BACKLOG pause ring=%d before=%s reports=%u initial_ms=%lld stalled_ms=%lld "
                "after=%s buffered=%zu full=%u overflow=%u other=%u\n",
                capacity, label(before), receiver.counts().reports, paused - start, resumed - paused,
                label(expired), buffered, events.full, events.overflow, events.other);
    if (expired != gnss::State::timeout || !buffered) {
        return std::unexpected("no-expired-backlog");
    }

    // Queued bytes have no arrival timestamp. Never give them the resume time.
    if (uart_flush_input(port) != ESP_OK) {
        return std::unexpected("flush");
    }
    const auto flushed = clock_ms();
    receiver = gnss::Receiver{flushed};
    const auto clean = receiver.state(flushed);
    if (const auto result = collect(queue, receiver, 1, flushed + 6'000); !result) {
        return result;
    }
    const auto recovered = clock_ms();
    std::printf("BACKLOG recover ring=%d reset=%s state=%s reports=%u recovery_ms=%lld\n",
                capacity, label(clean), label(receiver.state(recovered)), receiver.counts().reports,
                recovered - flushed);
    return {};
}
}  // namespace

extern "C" void app_main() {
    vTaskDelay(pdMS_TO_TICKS(750));
    std::printf("BACKLOG begin rx=%d baud=%d timeout_ms=%lld elf=", rx_pin, baud,
                static_cast<long long>(gnss::Receiver::timeout_ms));
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
    for (const auto capacity : {2048, 8192}) {
        const auto queue = open_receiver(capacity);
        const auto result = trial(queue, capacity);
        ESP_ERROR_CHECK(uart_driver_delete(port));
        if (!result) {
            std::printf("BACKLOG failed ring=%d reason=%s\n", capacity, result.error());
            return;
        }
    }
    std::printf("BACKLOG end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
