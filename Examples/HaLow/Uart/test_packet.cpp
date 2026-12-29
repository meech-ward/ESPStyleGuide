#include "main/packet.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <string_view>

namespace {
using namespace wnb;
using namespace std::literals;

constexpr Link sender{{2, 3, 4, 5, 6, 0xff}, {8, 9, 10, 11, 12, 0x80}, 0xa1b2c3d4};
constexpr Link receiver{sender.peer, sender.local, sender.run};

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "Packet check failed at line %u\n", static_cast<unsigned>(site.line()));
        std::exit(1);
    }
}

void wire() {
    constexpr auto request = "\x08\x09\x0a\x0b\x0c\x80\x02\x03\x04\x05\x06\xff"
                             "00Q1\xa1\xb2\xc3\xd4\x01\0\r\n"sv;
    constexpr auto response = "\x02\x03\x04\x05\x06\xff\x08\x09\x0a\x0b\x0c\x80"
                              "HIR1\xa1\xb2\xc3\xd4\x01\0\r\n"sv;
    const auto packet = make_packet(sender, 1, false);
    check(std::string_view{packet.bytes.data(), packet.size} == request);
    check(matches(response, sender, 1, true));
    const auto longer = make_packet(sender, 2, false);
    const std::string_view bytes{longer.bytes.data(), longer.size};
    check(bytes.substr(24).starts_with("\r\nOK\r\n+RXDATA:24\r\n\0\x25\x4a\x6f\x94"sv));
}

void round_trip(unsigned seq, bool reply) {
    const auto packet = make_packet(sender, seq, reply);
    constexpr std::array<unsigned, 5> sizes{24, 48, 64, 96, 128};
    check(packet.size == sizes[(seq - 1) % sizes.size()]);
    std::array<char, 513> storage{};
    std::copy_n(packet.bytes.begin(), packet.size, storage.begin());
    const std::string_view frame{storage.data(), packet.size};
    check(!matches(frame, receiver, seq, reply));
    storage[12] = 'H';
    storage[13] = 'I';
    check(matches(frame, receiver, seq, reply));
    check(!matches(frame, sender, seq, reply));
    check(!matches(frame, receiver, seq, !reply));
    check(!matches(frame, receiver, seq > 5 ? seq - 5 : seq + 5, reply));
    auto stale = receiver;
    --stale.run;
    check(!matches(frame, stale, seq, reply));
    check(!matches({storage.data(), packet.size + 1}, receiver, seq, reply));
    for (std::size_t i = 0; i < packet.size; ++i) {
        check(!matches(frame.substr(0, i), receiver, seq, reply));
        for (unsigned bit = 0; bit < 8; ++bit) {
            storage[i] ^= 1u << bit;
            check(!matches(frame, receiver, seq, reply));
            storage[i] ^= 1u << bit;
        }
    }
}
}  // namespace

int main() {
    wire();
    for (unsigned seq = 1; seq <= 20; ++seq) {
        round_trip(seq, true);
        round_trip(seq, false);
    }
    for (unsigned seq : {0u, 21u, ~0u}) {
        check(!frame_size(seq));
        check(!make_packet(sender, seq, false).size);
        check(!matches({}, receiver, seq, true));
    }
    constexpr Link invalid{sender.local, sender.peer, 0};
    check(!make_packet(invalid, 1, true).size);
    auto missing_run = make_packet(receiver, 1, false);
    missing_run.bytes[12] = 'H';
    missing_run.bytes[13] = 'I';
    std::fill_n(missing_run.bytes.begin() + 16, 4, '\0');
    check(!matches({missing_run.bytes.data(), missing_run.size}, invalid, 1, false));
    std::puts("UART packet checks passed 20 sequences in both directions, truncations and single-bit changes.");
}
