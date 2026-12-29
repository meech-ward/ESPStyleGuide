#include "exchange.hpp"
#include "packet.hpp"

#include <driver/uart.h>
#include <esp_timer.h>

#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <deque>
#include <string>
#include <string_view>
#include <utility>

namespace {
std::int64_t now{};
std::string input;
std::deque<std::string> replies;
bool late{};
unsigned writes{};
constexpr std::string_view ping = "PING 12345678 020000000001 020000000002";
constexpr std::string_view echo = "ECHO 12345678 020000000001 020000000002";

std::string first_frame(bool reply) {
    constexpr wnb::Link peer{{2, 0, 0, 0, 0, 2}, {2, 0, 0, 0, 0, 1}, 0x12345678};
    auto packet = wnb::make_packet(peer, 1, reply);
    packet.bytes[12] = 'H';
    packet.bytes[13] = 'I';
    return "+RXDATA:24\r\n" + std::string(packet.bytes.data(), packet.size);
}

void run(const char* label, std::deque<std::string> script, int expected = ESP_ERR_INVALID_RESPONSE,
         bool delayed = false, std::string_view role = ping) {
    std::printf("CASE %s\n", label);
    now = 0;
    writes = 0;
    input = role == echo ? first_frame(false) : "";
    replies = std::move(script);
    late = delayed;
    const int actual = wnb::exchange(nullptr, role);
    if (actual != expected || !replies.empty()) {
        std::abort();
    }
    std::printf("RESULT status=%d writes=%u elapsed=%lld\n", actual, writes, static_cast<long long>(now));
}
}  // namespace

std::int64_t esp_timer_get_time() {
    return now;
}

void vTaskDelay(unsigned ticks) {
    now += ticks * 10'000;
}

int uart_read_bytes(int, void* dst, std::size_t, unsigned ticks) {
    if (input.empty()) {
        vTaskDelay(ticks);
        return 0;
    }
    if (late && input.size() == 1 && replies.empty()) {
        now = 1'000'007;
    }
    *static_cast<char*>(dst) = input.front();
    input.erase(0, 1);
    return 1;
}

int uart_write_bytes(int, const void*, std::size_t len) {
    if (replies.empty()) {
        std::abort();
    }
    input += replies.front();
    replies.pop_front();
    ++writes;
    return static_cast<int>(len);
}

int main() {
    const std::string ok = "OK\r\n";
    const std::string frame = "+RXDATA:24\r\n" + std::string(24, 'X');
    run("badheader", {ok, ok + "+RXDATA:invalid\r\n"});
    run("longline", {ok, ok + std::string(193, 'Y')});
    run("partialline", {ok, ok + "hidden"});
    run("partialframe", {ok, ok + "+RXDATA:24\r\nsecret"});
    run("lateframe", {ok, ok + frame}, ESP_ERR_INVALID_RESPONSE, true);
    run("lateline", {ok, ok + "unknown\r\n"}, ESP_ERR_INVALID_RESPONSE, true);
    run("strayok", {ok, ok + ok});
    run("strayerror", {ok, ok + "ERROR\r\n"});
    run("prompt", {"O"});
    run("receipt", {ok, "O"});
    run("receiptframe", {ok, "+RXDATA:24\r\nabc"});
    run("negative", {ok, "ERROR\r\n"});
    run("earlyframe", {ok, frame});
    run("noprompt", {""}, ESP_ERR_TIMEOUT);
    run("noreceipt", {ok, ""}, ESP_ERR_TIMEOUT);
    run("silentpeer", {ok, ok, ok, ok}, ESP_ERR_TIMEOUT);

    // Force a missing prompt after exactly one turnaround in each role.
    run("pingguard", {ok, ok + first_frame(true), ""}, ESP_ERR_TIMEOUT);
    run("echoguard", {""}, ESP_ERR_TIMEOUT, false, echo);
}
