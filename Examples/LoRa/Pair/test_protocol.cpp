#include "main/protocol.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>

namespace {
using namespace pairlab;

constexpr std::uint32_t run = 0x89abcdef;
static_assert(count == 8 && attempts == 3);
constexpr Frame first{'W', 'L', 1, 1, 0x89, 0xab, 0xcd, 0xef, 0, 0, 0, 1};
constexpr Frame last_ack{'W', 'L', 1, 2, 0x89, 0xab, 0xcd, 0xef, 0, 0, 0, 8};
static_assert(encode({Kind::request, run, 1}) == first);
static_assert(encode({Kind::ack, run, 8}) == last_ack);
static_assert(matches_ack(*decode(last_ack), run, 8));

void require(bool ok, const char* why) {
    if (!ok) {
        std::fprintf(stderr, "%s\n", why);
        std::exit(1);
    }
}

void check_frame() {
    std::array<std::uint8_t, 255> buffer{};
    std::ranges::copy(first, buffer.begin());
    for (unsigned n = 0; n <= buffer.size(); ++n) {
        const auto packet = decode(std::span{buffer}.first(n));
        require(packet.has_value() == (n == first.size()), "Wrong frame length check");
    }
    for (unsigned i = 0; i < 4; ++i) {
        for (unsigned value = 0; value < 256; ++value) {
            auto frame = first;
            frame[i] = static_cast<std::uint8_t>(value);
            const auto valid = value == first[i] || (i == 3 && value == 2);
            require(decode(frame).has_value() == valid, "Invalid marker, version or kind check");
        }
    }
    for (const auto seq : {0u, 9u, 257u, 65537u, 0x80000001u, 0xffffffffu}) {
        const Packet request{Kind::request, run, seq};
        require(!decode(encode(request)), "Invalid sequence accepted on wire");
        require(Receiver{run}.accept(request) == Decision::ignore, "Invalid sequence accepted");
        require(!matches_ack({Kind::ack, run, seq}, run, seq), "ACK outside sequence range");
    }
    require(!decode(encode({Kind::request, 0, 1})), "Zero run on wire");
    require(Receiver{0}.accept({Kind::request, 0, 1}) == Decision::ignore, "Zero run request");
    require(!matches_ack({Kind::ack, 0, 1}, 0, 1), "Zero run ACK");
}

void check_delivery() {
    Receiver receiver{run};
    for (unsigned seq = 1; seq <= count; ++seq) {
        for (const auto other : {Packet{Kind::ack, run, seq}, Packet{Kind::request, run + 1, seq},
                                 Packet{Kind::request, run, seq + 1}}) {
            require(receiver.accept(other) == Decision::ignore, "Unexpected request accepted");
        }
        require(receiver.delivered() == seq - 1, "Rejected packet changed delivery count");
        require(!matches_ack({Kind::request, run, seq}, run, seq), "Request accepted as ACK");
        require(!matches_ack({Kind::ack, run + 1, seq}, run, seq), "Foreign ACK accepted");
        require(!matches_ack({Kind::ack, run, seq - 1}, run, seq), "Stale ACK accepted");

        // Lose every ACK before the final attempt, including for packet eight.
        bool confirmed = false;
        for (unsigned attempt = 1; attempt <= attempts; ++attempt) {
            const auto request = decode(encode({Kind::request, run, seq}));
            require(request.has_value(), "Request lost in encoding");
            const auto decision = receiver.accept(*request);
            require(decision == (attempt == 1 ? Decision::deliver : Decision::repeat),
                    "Lost ACK caused a second delivery or no reply");
            require(receiver.delivered() == seq, "Wrong delivery count");
            if (attempt == attempts) {
                const auto ack = decode(encode({Kind::ack, request->run, request->seq}));
                confirmed = ack && matches_ack(*ack, run, seq);
            }
        }
        require(confirmed, "Retry never confirmed");
        require(receiver.accept({Kind::request, run, seq - 1}) == Decision::ignore,
                "Replied to an older packet");
    }
    require(receiver.accept({Kind::request, run, count + 1}) == Decision::ignore,
            "Delivery past end of run");
    require(receiver.delivered() == count, "Wrong final delivery count");
}

void check_commands() {
    constexpr auto send = parse("SEND 00000001");
    constexpr auto listen = parse("LISTEN 89abcdef");
    constexpr auto drop = parse("DROP ffffffff");
    static_assert(send && send->role == Role::send && send->run == 1);
    static_assert(listen && listen->role == Role::listen && listen->run == run);
    static_assert(drop && drop->role == Role::drop && drop->run == 0xffffffff);
    for (const auto bad : {"", "SEND", "SEND ", "send 12345678", "PING 12345678",
                           "SEND 00000000", "LISTEN 1234567", "DROP 123456789", "SEND 1234567A",
                           "SEND 0x123456", "DROP +1234567", "DROP -1234567", "SEND abcdefgx",
                           " SEND 12345678", "SEND  12345678", "SEND\t12345678", "SEND 12345678 ",
                           "LISTEN 12345678\r", "DROP 12345678\n", "SEND 12345678\r\n"}) {
        require(!parse(bad), "Malformed command accepted");
    }
    require(!parse(std::string_view{"SEND 1234\0abc", 13}), "Embedded NUL accepted");
}
}  // namespace

int main() {
    check_frame();
    check_delivery();
    check_commands();
    std::puts("Pair commands, wire format, ordered delivery and lost ACK retries passed");
}
