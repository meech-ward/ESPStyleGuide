#include "main/command.hpp"
#include "main/protocol.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <span>
#include <string>
#include <string_view>

namespace {
using receipt::Mode;
using receipt::Side;
using receipt::parse;
using delivery::Kind;
using pairlab::decode;
constexpr std::uint32_t run = 0x12ab34cd;

void require(bool ok, const char* why) {
    if (!ok) {
        std::fprintf(stderr, "%s\n", why);
        std::exit(1);
    }
}

void check_commands() {
    struct Case {
        std::string_view line;
        Side side;
        Mode mode;
        bool samples;
    };
    constexpr Case cases[]{
        {"TX SEED 12ab34cd 11100011", Side::tx, Mode::seed, true},
        {"TX CUT 12ab34cd 11100011", Side::tx, Mode::cut, true},
        {"RX SEED 12ab34cd", Side::rx, Mode::seed, false},
        {"RX CUT 12ab34cd", Side::rx, Mode::cut, false},
        {"TX RESUME 12ab34cd", Side::tx, Mode::resume, false},
        {"RX RESUME 12ab34cd", Side::rx, Mode::resume, false},
        {"TX INSPECT 12ab34cd", Side::tx, Mode::inspect, false},
        {"RX INSPECT 12ab34cd", Side::rx, Mode::inspect, false},
    };
    using Values = std::array<std::uint32_t, 8>;
    constexpr Values samples{1, 1, 1, 0, 0, 0, 1, 1};
    for (const auto& test : cases) {
        const auto command = parse(test.line);
        require(command && command->side == test.side && command->mode == test.mode &&
                    command->run == run && command->values == (test.samples ? samples : Values{}),
                "Parsed the wrong command");
        for (unsigned i = 0; i < test.line.size(); ++i) {
            require(!parse(test.line.substr(0, i)), "Accepted a truncated command");
        }
        for (const auto suffix : {" ", "\r", "\n", " 11100011", "0"}) {
            require(!parse(std::string{test.line} + suffix), "Accepted trailing bytes");
        }
    }
    for (const auto line : {"RX SEND 12345678", "RX CUT 00000000", "TX CUT 00000000 11100011", "RX CUT 0x123456",
                            "RX CUT +1234567", "RX CUT -1234567", "rx CUT 12345678",
                            "TX seed 12345678 11100011", "TX  CUT 12345678 11100011",
                            "TX CUT 12345678\t11100011", "TX CUT 1234567811100011"}) {
        require(!parse(line), "Malformed command accepted");
    }
    const auto low = parse("RX CUT 00000001");
    const auto high = parse("TX RESUME ffffffff");
    require(low && low->run == 1 && high && high->run == 0xffffffffu, "Rejected a valid run");
    for (unsigned i = 0; i < 256; ++i) {
        std::string line{"TX SEED 12ab34cd 00000000"};
        Values expected{};
        for (unsigned bit = 0; bit < 8; ++bit) {
            expected[bit] = (i >> bit) & 1;
            line[17 + bit] += expected[bit];
        }
        const auto batch = parse(line);
        require(batch && batch->values == expected, "Lost a binary sample");
        line[8] = static_cast<char>(i);
        const bool hex = ('0' <= i && i <= '9') || ('a' <= i && i <= 'f');
        require(parse(line).has_value() == hex, "Unexpected run alphabet");
        line[8] = '1';
        line[17] = static_cast<char>(i);
        require(parse(line).has_value() == (i == '0' || i == '1'), "Unexpected sample alphabet");
    }
}

void check_packets() {
    // Independent network-order fixtures with CRC-32 from zlib.
    constexpr pairlab::Frame data{'D', 'A', 'T', '1', 0x12, 0xab, 0x34, 0xcd, 0, 0, 0, 1,
                                  0, 0, 0, 0, 0xa6, 0x33, 0x80, 0x13};
    constexpr pairlab::Frame ack{'A', 'C', 'K', '1', 0x12, 0xab, 0x34, 0xcd, 0, 0, 0, 8,
                                 0, 0, 0, 1, 0x3e, 0xdd, 0x36, 0xe9};
    require(pairlab::encode({Kind::data, {run, 1, 0}}) == data &&
                pairlab::encode({Kind::ack, {run, 8, 1}}) == ack, "Wrong packet bytes");
    for (auto kind : {Kind::data, Kind::ack}) {
        for (unsigned id = 1; id <= 8; ++id) {
            for (unsigned value : {0u, 1u}) {
                const delivery::Reading reading{run, id, value};
                const auto packet = decode(pairlab::encode({kind, reading}));
                require(packet && packet->kind == kind && packet->reading == reading,
                        "Wrong packet on round trip");
            }
        }
        for (delivery::Reading invalid : {delivery::Reading{0, 1, 1}, {run, 0, 0}, {run, 9, 1},
                                          {run, 8, 2}, {run, 1, 0xffffffffu}}) {
            require(!decode(delivery::pack(kind, invalid)), "Accepted a reading outside the batch");
        }
    }
    for (const auto& frame : {data, ack}) {
        for (unsigned i = 0; i < frame.size(); ++i) {
            require(!decode(std::span{frame}.first(i)), "Accepted a short packet");
            for (unsigned bit = 0; bit < 8; ++bit) {
                auto changed = frame;
                changed[i] ^= 1u << bit;
                require(!decode(changed), "Accepted a damaged packet");
            }
        }
    }
    std::array<std::uint8_t, 21> extra{};
    std::ranges::copy(data, extra.begin());
    require(!decode(extra), "Accepted a long packet");
}
}  // namespace

int main() {
    check_commands();
    check_packets();
    std::puts("Delivery commands, binary batches, packet bounds and CRC checks passed");
}
