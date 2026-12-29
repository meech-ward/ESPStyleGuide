#include "radio.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <array>
#include <cstdio>
#include <string_view>

namespace {
using namespace pairlab;

long long now_ms() {
    return esp_timer_get_time() / 1000;
}

std::string_view command_line() {
    static std::array<char, 15> line;
    std::size_t length{};
    bool invalid{};
    for (;;) {
        char byte{};
        if (usb_serial_jtag_read_bytes(&byte, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (byte == '\n') {
            if (!invalid && length) {
                return {line.data(), length};
            }
            if (invalid) {
                std::puts("PAIR rejected");
            }
            length = 0;
            invalid = false;
        } else if (length == line.size() || byte < ' ' || byte > '~') {
            invalid = true;
        } else {
            line[length++] = byte;
        }
    }
}

Result<void> send_batch(wio::Bus& bus, std::uint32_t run) {
    unsigned sent{};
    for (unsigned seq = 1; seq <= count; ++seq) {
        bool confirmed = false;
        for (unsigned attempt = 1; attempt <= attempts; ++attempt) {
            const auto start = now_ms();
            const auto tx = transmit(bus, {Kind::request, run, seq});
            if (!tx) {
                return tx;
            }
            ++sent;
            const auto limit = now_ms() + 350;
            for (;;) {
                const auto remaining = limit - now_ms();
                if (remaining <= 0) {
                    break;
                }
                const auto rx = receive(bus, static_cast<unsigned>(remaining));
                if (!rx) {
                    return std::unexpected(rx.error());
                }
                const auto& heard = *rx;
                if (heard && matches_ack(heard->packet, run, seq)) {
                    std::printf("PAIR ack seq=%u try=%u ms=%lld rssi=%d snr=%d\n", seq, attempt,
                                now_ms() - start, heard->rssi_dbm, heard->snr_db);
                    confirmed = true;
                    break;
                }
            }
            if (confirmed) {
                break;
            }
            std::printf("PAIR missed seq=%u try=%u ms=%lld\n", seq, attempt, now_ms() - start);
        }
        if (!confirmed) {
            std::printf("PAIR unconfirmed seq=%u sent=%u\n", seq, sent);
            return {};
        }
        vTaskDelay(pdMS_TO_TICKS(80));
    }
    std::printf("PAIR confirmed total=%u sent=%u\n", count, sent);
    return {};
}

Result<void> listen(wio::Bus& bus, Command command) {
    Receiver receiver{command.run};
    unsigned repeats{}, replies{}, ignored{};
    auto limit = now_ms() + 12'000;
    for (;;) {
        const auto left = limit - now_ms();
        if (left <= 0 || replies >= count * attempts) {
            break;
        }
        const auto rx = receive(bus, static_cast<unsigned>(std::min(left, 1'000LL)));
        if (!rx) {
            return std::unexpected(rx.error());
        }
        if (!*rx) {
            continue;
        }
        const auto& [packet, rssi, snr] = **rx;
        const auto decision = receiver.accept(packet);
        if (decision == Decision::ignore) {
            ++ignored;
            continue;
        }
        const bool repeat = decision == Decision::repeat;
        repeats += repeat;
        // Lose the last ACK on purpose. Keep the session alive for its retry.
        const bool drop = command.role == Role::drop && !repeat && packet.seq == count;
        if (!drop) {
            vTaskDelay(pdMS_TO_TICKS(50));  // Allow the sender to switch from TX to RX.
            const auto tx = transmit(bus, {Kind::ack, command.run, packet.seq});
            if (!tx) {
                return tx;
            }
            ++replies;
        }
        std::printf("PAIR %s seq=%u reply=%u rssi=%d snr=%d\n",
                    repeat ? "repeat" : "deliver", packet.seq, unsigned(!drop), rssi, snr);
        if (packet.seq == count && !repeat) {
            limit = std::min(limit, now_ms() + 1'500);
        }
    }
    std::printf("PAIR received total=%u repeats=%u replies=%u ignored=%u\n",
                receiver.delivered(), repeats, replies, ignored);
    return {};
}

Result<void> experiment(wio::Bus& bus, Command command) {
    if (command.role == Role::send) {
        return send_batch(bus, command.run);
    }
    return listen(bus, command);
}

void finish(wio::Bus& bus, Result<void> result) {
    if (!result) {
        // Keep the first error. A failed SPI completion forbids more bus commands.
        const auto cleanup = bus.receive_path(false);
        std::printf("PAIR failed stage=%s sdk=%d cleanup=%d\n", result.error(), bus.error(), cleanup);
        return;
    }
    std::printf("PAIR end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t console{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&console));
    usb_serial_jtag_vfs_use_driver();
    static wio::Bus bus;
    ESP_ERROR_CHECK(bus.open());
    const auto configured = pairlab::configure(bus);
    if (!configured) {
        finish(bus, configured);
        return;
    }
    // One experiment per boot. The radio waits in standby for an exact USB command.
    std::printf("PAIR ready chip=%s hz=%lu dbm=%d elf=", CONFIG_IDF_TARGET,
                static_cast<unsigned long>(pairlab::frequency_hz), pairlab::power_dbm);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
    for (;;) {
        const auto line = command_line();
        if (line == "CHECK") {
            const auto start = now_ms();
            const auto rx = pairlab::receive(bus, 300);
            if (!rx) {
                finish(bus, std::unexpected(rx.error()));
                return;
            }
            std::printf("PAIR check ms=%lld packet=%u\n", now_ms() - start, unsigned(rx->has_value()));
            finish(bus, {});
            return;
        }
        if (const auto command = pairlab::parse(line)) {
            std::printf("PAIR begin %.*s\n", int(line.size()), line.data());
            finish(bus, experiment(bus, *command));
            return;
        }
        std::puts("PAIR rejected");
    }
}
