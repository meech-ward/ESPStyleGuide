#include "main/probe.hpp"

#include <cstdio>
#include <cstdlib>

namespace {
using wio::Bytes;
using wio::Verdict;

void require(bool ok, const char* why) {
    if (!ok) {
        std::fprintf(stderr, "%s\n", why);
        std::exit(1);
    }
}
}  // namespace

int main() {
    // Independently pin every MOSI byte. No oscillator, RF or transmit commands.
    constexpr std::array expected{
        Bytes{0x80, 0, 0}, Bytes{0xc0, 0, 0}, Bytes{0x8a, 0, 0},
        Bytes{0x11, 0, 0}, Bytes{0x8a, 1, 0}, Bytes{0x11, 0, 0},
    };
    static_assert(wio::sequence.size() == expected.size());
    for (unsigned i = 0; i < expected.size(); ++i) {
        const auto& step = wio::sequence[i];
        require(step.bytes == expected[i], "Unexpected command");
        require(step.size() == ((i == 3 || i == 5) ? 3u : 2u), "Incorrect transaction length");
    }

    for (const auto index : {1, 3, 5}) {
        const auto& step = wio::sequence[index];
        const auto type = static_cast<std::uint8_t>(index == 5);
        for (const auto level : {0x00, 0xff}) {
            const auto byte = static_cast<std::uint8_t>(level);
            require(check(step, {byte, byte, byte}) == Verdict::wrong_mode, "Floating MISO accepted");
        }
        for (const auto mode : {0x00, 0x10, 0x30, 0x40, 0x50, 0x60, 0x70}) {
            require(check(step, {0, static_cast<std::uint8_t>(mode), type}) == Verdict::wrong_mode,
                    "Expected RC standby");
        }
        for (const auto status : {0x26, 0x28, 0x2a}) {
            require(check(step, {0, static_cast<std::uint8_t>(status), type}) == Verdict::command_error,
                    "Failure bits were ignored");
        }
        require(check(step, {0xff, 0x22, type}) == Verdict::ok, "Unexpected first-byte check");
        require(check(step, {0, 0x24, type}) == Verdict::ok, "Expected valid read");
        if (index != 1) {
            for (unsigned value = 0; value < 256; ++value) {
                const auto result = check(step, {0, 0x24, static_cast<std::uint8_t>(value)});
                require(result == (value == type ? Verdict::ok : Verdict::wrong_type),
                        "Wrong packet type result");
            }
        }
    }
    std::puts("Wio command sequence, standby status and both packet-type readbacks passed");
}
