#include "main/receiver.hpp"

#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <string>

namespace {
using gnss::Receiver;
using gnss::State;
using namespace std::literals;

// Synthetic 1 Hz fixture with a fixed checksum independent of the helper below.
constexpr auto fix = "$GPGGA,123519.000,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*59\r\n"sv;

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "GNSS check failed at line %u\n", static_cast<unsigned>(site.line()));
        std::exit(1);
    }
}

std::string sentence(std::string_view payload) {
    unsigned checksum{};
    for (const auto c : payload) {
        checksum ^= static_cast<unsigned char>(c);
    }
    char suffix[6]{};
    std::snprintf(suffix, sizeof suffix, "*%02X\r\n", checksum);
    return "$" + std::string(payload) + suffix;
}

void transitions() {
    Receiver receiver{500};
    check(receiver.state(3'499) == State::waiting);
    check(receiver.state(3'500) == State::timeout);
    const auto no_fix = sentence("GNGGA,,,,,,0,00,99.99,,,,,,");
    receiver.feed(no_fix, 4'000);
    check(receiver.state(4'000) == State::no_fix);
    receiver.feed(fix, 5'000);
    check(receiver.state(5'000) == State::fix);
    receiver.feed(fix, 6'000);
    receiver.feed(sentence("GNRMC,,V,,,,,,,,,,,N,V"), 6'500);
    receiver.feed("$GPGGA,0*00\r\n", 7'000);
    check(receiver.state(7'999) == State::fix);
    check(receiver.state(8'000) == State::timeout);
    const auto counts = receiver.counts();
    check(counts.reports == 2 && counts.fixes == 1 && counts.repeats == 1 &&
          counts.rejected == 1 && counts.other == 1);
    const auto next = sentence("GNGGA,123520.000,0000.00000,S,00000.00000,W,2,21,0.7,5.5,M,0.0,M,,");
    receiver.feed(next, 8'100);
    check(receiver.state(8'100) == State::fix);
    receiver.feed(no_fix, 8'200);
    check(receiver.state(8'200) == State::no_fix);
    receiver.feed(next, 8'300);
    check(receiver.state(8'300) == State::no_fix);
    receiver.feed(sentence("BDGGA,235959.000,9000.00,N,18000.00,E,1,04,1.0,3.0,M,0.0,M,,"), 8'400);
    check(receiver.state(8'400) == State::fix);
    receiver.feed(sentence("GLGGA,000000.000,0100.0,N,00100.0,E,6,00,1.0,3.0,M,0.0,M,,"), 8'500);
    check(receiver.state(8'500) == State::estimated);
    check(receiver.state(11'500) == State::timeout);
}

void framing() {
    for (std::size_t i = 0; i < fix.size(); ++i) {
        Receiver receiver{0};
        receiver.feed(fix.substr(0, i), 0);
        check(receiver.state(0) == State::waiting);
        receiver.feed(fix.substr(i), 1);
        check(receiver.state(1) == State::fix);

        receiver.feed(fix.substr(0, i), 2);
        receiver = Receiver{3};
        if (i > 0) {
            receiver.feed(fix.substr(i), 4);
        }
        check(receiver.state(4) == State::waiting && receiver.counts().reports == 0);
        receiver.feed(fix, 5);
        check(receiver.state(5) == State::fix);
    }

    Receiver receiver{0};
    receiver.feed(fix.substr(0, 12), 1);
    receiver.feed(fix.substr(12), 3'001);
    check(receiver.state(3'001) == State::timeout);
    receiver.feed("noise\r\n$GPGGA,truncated", 3'002);
    receiver.feed("$" + std::string(512, 'a') + "\r\n", 3'003);
    check(receiver.counts().rejected == 3);
    receiver.feed(std::string(fix) + sentence("GNGGA,,,,,,0,00,99.99,,,,,,"), 3'004);
    check(receiver.state(3'004) == State::no_fix && receiver.counts().reports == 2);
}

void invalid() {
    for (std::size_t i = 0; i < fix.size(); ++i) {
        for (unsigned bit = 0; bit < 8; ++bit) {
            std::string damaged{fix};
            damaged[i] ^= 1u << bit;
            Receiver receiver{0};
            receiver.feed(damaged, 1);
            check(receiver.state(1) == State::waiting);
            for (const char c : fix) {
                receiver.feed({&c, 1}, 2);
            }
            check(receiver.state(2) == State::fix);
        }
    }

    Receiver receiver{0};
    for (const auto payload : {
             "GNGGA,070000.0,1200.0,N,00100.0,E,1,08"sv,
             "GNGGA,070000.0,1200.0,N,00100.0,E,1,08,1,0,M,0,M,,,"sv,
             "GNGGA,240000.0,1200.0,N,00100.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,076000.0,1200.0,N,00100.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1260.0,N,00100.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,9000.1,N,00100.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1200.0,N,18001.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1200.0,E,00100.0,E,1,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1200.0,N,00100.0,E,9,08,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1200.0,N,00100.0,E,1,00,1,0,M,0,M,,"sv,
             "GNGGA,070000.0,1200.0,N,00100.0,E,1,08,1,0,M,0,M,,\0"sv,
             "GNGGA,,,,,,1,08,1,0,M,0,M,,"sv}) {
        const auto before = receiver.counts().rejected;
        receiver.feed(sentence(payload), 1);
        check(receiver.state(1) == State::waiting && receiver.counts().rejected == before + 1);
    }
}
}  // namespace

int main() {
    transitions();
    framing();
    invalid();
    std::puts("GNSS checks passed for quality, expiry, split input, damaged frames and reset.");
}
