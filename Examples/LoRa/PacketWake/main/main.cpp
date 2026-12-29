#include "radio.hpp"

#include <driver/gpio.h>
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_sleep.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <sx126x.h>

#include <array>
#include <cstdio>
#include <expected>
#include <optional>
#include <string_view>

namespace {
using namespace pairlab;
constexpr auto ok = SX126X_STATUS_OK;
constexpr auto gpio = 1U << ESP_SLEEP_WAKEUP_GPIO;
constexpr auto timer = 1U << ESP_SLEEP_WAKEUP_TIMER;

struct Event {
    long long elapsed_us;
    sx126x_irq_mask_t irq;
    unsigned seq;
    Decision action;
    bool replied;
    int rssi_dbm;
    int snr_db;
};
struct Report {
    std::array<Event, count * attempts + 1> events{};
    unsigned used{}, delivered{}, repeats{}, ignored{}, replies{};
    bool automatic{};
};

// Only service a packet after both the waking pin and the modem agree.
// No raw bytes or unrelated payloads are sent to USB.
Result<void> read_request(wio::Bus& bus, Receiver& receiver, Event& event) {
    sx126x_rx_buffer_status_t rx{};
    sx126x_lora_cr_t coding{};
    bool crc{};
    Frame frame{};
    if (sx126x_get_rx_buffer_status(&bus, &rx) != ok ||
        sx126x_get_lora_params_from_header(&bus, &coding, &crc) != ok ||
        !crc || coding != SX126X_LORA_CR_4_5 || rx.pld_len_in_bytes != frame.size()) {
        return std::unexpected("header");
    }
    sx126x_pkt_status_lora_t signal{};
    if (sx126x_read_buffer(&bus, rx.buffer_start_pointer, frame.data(), frame.size()) != ok ||
        sx126x_get_lora_pkt_status(&bus, &signal) != ok) {
        return std::unexpected("packet");
    }
    const auto packet = decode(frame);
    if (!packet || packet->kind != Kind::request) {
        return std::unexpected("unrelated-packet");
    }
    event.seq = packet->seq;
    event.rssi_dbm = signal.rssi_pkt_in_dbm;
    event.snr_db = signal.snr_pkt_in_db;
    event.action = receiver.accept(*packet);
    return {};
}

Result<void> wait_for_irq(wio::Bus& bus, Event& event, unsigned window_ms) {
    if (bus.irq() || esp_sleep_enable_timer_wakeup((window_ms + 200) * 1000) != ESP_OK ||
        bus.receive_path(true) != ESP_OK || sx126x_set_rx(&bus, window_ms) != ok) {
        return std::unexpected("arm");
    }
    if (bus.irq()) {
        // This experiment counts actual wakes. The pending case is a separate lab.
        return std::unexpected("already-pending");
    }
    const auto before = esp_timer_get_time();
    const auto slept = esp_light_sleep_start();
    event.elapsed_us = esp_timer_get_time() - before;
    const auto causes = esp_sleep_get_wakeup_causes();
    const bool high = bus.irq();
    if (sx126x_get_and_clear_irq_status(&bus, &event.irq) != ok ||
        ((event.irq & SX126X_IRQ_RX_DONE) && sx126x_handle_rx_done(&bus) != ok) ||
        sx126x_set_standby(&bus, SX126X_STANDBY_CFG_RC) != ok || bus.receive_path(false) != ESP_OK) {
        return std::unexpected("cleanup");
    }
    if (slept != ESP_OK || causes != gpio || !high || bus.irq()) {
        return std::unexpected(causes == timer ? "backup-timer" : "wake");
    }
    return {};
}

Result<void> listen(wio::Bus& bus, Command command, Report& report) {
    // GPIO38 drives RF_SW1. Keep its active configuration during light sleep
    // unless this is the explicit control trial with the SDK's normal selection.
    if (!report.automatic && gpio_sleep_sel_dis(GPIO_NUM_38) != ESP_OK) {
        return std::unexpected("rf-switch");
    }
    Receiver receiver{command.run};
    for (auto& event : report.events) {
        const auto window = report.used ? 1'200U : 4'500U;
        if (const auto result = wait_for_irq(bus, event, window); !result) {
            return result;
        }
        ++report.used;
        if (event.irq == SX126X_IRQ_TIMEOUT) {
            return {};
        }
        if (event.irq != SX126X_IRQ_RX_DONE) {
            return std::unexpected("radio-event");
        }
        if (const auto result = read_request(bus, receiver, event); !result) {
            return result;
        }
        if (event.action == Decision::ignore) {
            ++report.ignored;
            continue;
        }
        report.delivered = receiver.delivered();
        report.repeats += event.action == Decision::repeat;
        if (command.role == Role::drop && event.seq == count && event.action == Decision::deliver) {
            continue;
        }
        vTaskDelay(pdMS_TO_TICKS(50));
        if (const auto sent = transmit(bus, {Kind::ack, command.run, event.seq}); !sent) {
            return sent;
        }
        event.replied = true;
        ++report.replies;
    }
    return std::unexpected("event-limit");
}

void show(const Report& report, Command command, const Result<void>& result) {
    std::printf("WAKE report run=%08lx rf=%s\n", static_cast<unsigned long>(command.run),
                report.automatic ? "auto" : "active");
    for (unsigned i = 0; i < report.used; ++i) {
        const auto& e = report.events[i];
        std::printf("WAKE event=%u irq=%04x elapsed_us=%lld\n", i + 1, unsigned(e.irq), e.elapsed_us);
        if (!e.seq) {
            continue;
        }
        if (e.action == Decision::ignore) {
            std::printf("WAKE ignored seq=%u\n", e.seq);
        } else {
            std::printf("PAIR %s seq=%u reply=%u rssi=%d snr=%d\n",
                        e.action == Decision::repeat ? "repeat" : "deliver",
                        e.seq, unsigned(e.replied), e.rssi_dbm, e.snr_db);
        }
    }
    if (!result) {
        std::printf("PAIR failed where=%s\n", result.error());
        return;
    }
    std::printf("PAIR received total=%u repeats=%u replies=%u ignored=%u\n",
                report.delivered, report.repeats, report.replies, report.ignored);
    std::printf("PAIR end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t config{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
    usb_serial_jtag_vfs_use_driver();
    wio::Bus bus;
    ESP_ERROR_CHECK(bus.open());
    if (const auto ready = pairlab::configure(bus); !ready) {
        std::printf("PAIR failed where=%s\n", ready.error());
        return;
    }
    ESP_ERROR_CHECK(gpio_wakeup_enable(GPIO_NUM_39, GPIO_INTR_HIGH_LEVEL));
    ESP_ERROR_CHECK(esp_sleep_enable_gpio_wakeup());
    std::printf("PAIR ready chip=%s hz=%lu dbm=%d elf=", CONFIG_IDF_TARGET,
                static_cast<unsigned long>(pairlab::frequency_hz), pairlab::power_dbm);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
    std::fflush(stdout);

    static Report report;
    std::optional<Command> active;
    Result<void> result;
    std::array<char, 21> line{};
    std::size_t length{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (length < line.size()) {
                line[length++] = c;
            }
            continue;
        }
        const std::string_view input{line.data(), length};
        const bool automatic = input.starts_with("AUTO LISTEN ");
        const auto request = pairlab::parse(automatic ? input.substr(5) : input);
        if (active && input == "SHOW") {
            show(report, *active, result);
        } else if (!active && request && request->role != Role::send) {
            report.automatic = automatic;
            active = request;
            std::printf("PAIR begin %.*s\n", int(length), line.data());
            std::fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(500));
            result = listen(bus, *active, report);
        } else if (length) {
            std::puts("PAIR rejected");
        }
        length = 0;
        std::fflush(stdout);
    }
}
