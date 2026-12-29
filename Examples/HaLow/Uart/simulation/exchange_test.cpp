#include "exchange.hpp"
#include "packet.hpp"

#include <driver/uart.h>
#include <esp_timer.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <source_location>
#include <string>

namespace {
constexpr wnb::Link local{{2, 0, 0, 0, 0, 1}, {2, 0, 0, 0, 0, 2}, 0x12345678};
constexpr wnb::Link remote{local.peer, local.local, local.run};
constexpr auto ping = "PING 12345678 020000000001 020000000002";
constexpr auto echo = "ECHO 12345678 020000000001 020000000002";

struct Step {
    std::string write;
    std::string response;
};
std::deque<Step> script;
std::string input;
std::int64_t now{};

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "UART simulation failed at line %u\n", static_cast<unsigned>(site.line()));
        std::exit(1);
    }
}

std::string frame(unsigned seq, bool reply) {
    auto packet = wnb::make_packet(remote, seq, reply);
    packet.bytes[12] = 'H';
    packet.bytes[13] = 'I';
    return "+RXDATA:" + std::to_string(packet.size) + "\r\n" + std::string(packet.bytes.data(), packet.size);
}

void expect_send(unsigned seq, bool reply, const std::string& response) {
    const auto packet = wnb::make_packet(local, seq, reply);
    script.push_back({"AT+TXDATA=" + std::to_string(packet.size) + "\n", "OK\r\n"});
    script.push_back({{packet.bytes.data(), packet.size}, response});
}

void run(std::string_view command, esp_err_t result, std::int64_t elapsed) {
    now = 0;
    check(wnb::exchange(nullptr, command) == result);
    check(script.empty() && input.empty());
    check(now == elapsed);
}
}  // namespace

std::int64_t esp_timer_get_time() {
    return now;
}

void vTaskDelay(unsigned ticks) {
    now += ticks * 10'000;
    check(now < 10'000'000);
}

int uart_read_bytes(int port, void* dst, std::size_t size, unsigned ticks) {
    check(port == UART_NUM_1 && ticks > 0);
    if (input.empty()) {
        vTaskDelay(ticks);
        return 0;
    }
    const auto n = input.copy(static_cast<char*>(dst), std::min<std::size_t>(size, 17));
    input.erase(0, n);
    return static_cast<int>(n);
}

int uart_write_bytes(int port, const void* src, std::size_t size) {
    check(port == UART_NUM_1 && !script.empty());
    check(script.front().write == std::string_view{static_cast<const char*>(src), size});
    input += script.front().response;
    script.pop_front();
    return static_cast<int>(size);
}

int main() {
    // A modem error, missing second OK, or partial frame cannot start a retry.
    expect_send(1, false, "ERROR\r\n");
    run(ping, ESP_ERR_INVALID_RESPONSE, 0);
    expect_send(1, false, "");
    run(ping, ESP_ERR_TIMEOUT, 1'000'000);
    expect_send(1, false, "OK\r\n+RXDATA:24\r\nabc");
    run(ping, ESP_ERR_INVALID_RESPONSE, 1'000'000);

    // A partially received status line also leaves no clean frame boundary.
    expect_send(1, false, "OK\r\n+DISCON");
    run(ping, ESP_ERR_INVALID_RESPONSE, 1'000'000);

    // No payload may follow a rejected or missing first prompt.
    script.push_back({"AT+TXDATA=24\n", "ERROR\r\n"});
    run(ping, ESP_ERR_INVALID_RESPONSE, 0);
    script.push_back({"AT+TXDATA=24\n", ""});
    run(ping, ESP_ERR_TIMEOUT, 1'000'000);

    // A fully accepted request with a silent peer permits one retry.
    expect_send(1, false, "OK\r\n");
    expect_send(1, false, "OK\r\n");
    run(ping, ESP_ERR_TIMEOUT, 2'170'000);

    // A valid old reply matches the size, yet still requires retrying 11.
    for (unsigned seq = 1; seq <= 20; ++seq) {
        if (seq == 11) {
            expect_send(seq, false, "OK\r\n" + frame(6, true));
        }
        expect_send(seq, false, "OK\r\n" + frame(seq, true));
    }
    run(ping, ESP_OK, 1'970'000);

    // Repeat both the first and final request. Neither advances the sequence
    // nor extends the final two-second window for a lost reply.
    input = frame(1, false);
    expect_send(1, true, "OK\r\n" + frame(1, false));
    for (unsigned seq = 1; seq < 20; ++seq) {
        expect_send(seq, true, "OK\r\n" + frame(seq + 1, false));
    }
    expect_send(20, true, "OK\r\n" + frame(20, false));
    expect_send(20, true, "OK\r\n");
    run(echo, ESP_OK, 2'800'000);
}
