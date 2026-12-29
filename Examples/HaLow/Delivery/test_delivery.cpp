#include "delivery.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <source_location>

namespace {
using namespace delivery;
constexpr std::uint32_t run = 0x12345678;

void check(bool condition, std::source_location where = std::source_location::current()) {
    if (!condition) {
        std::fprintf(stderr, "Delivery check failed at line %u\n", where.line());
        std::exit(1);
    }
}

void wire() {
    constexpr Reading reading{run, 0x01020304, 0};
    // CRC values from zlib.crc32 on the first 16 bytes of each record.
    constexpr Packet data{'D', 'A', 'T', '1', 0x12, 0x34, 0x56, 0x78, 1, 2, 3, 4,
                          0, 0, 0, 0, 0x2e, 0x7c, 0x38, 0x77};
    constexpr Packet ack{'A', 'C', 'K', '1', 0x12, 0x34, 0x56, 0x78, 1, 2, 3, 4,
                         0, 0, 0, 0, 0xcc, 0x85, 0xdc, 0x6a};
    check(pack(Kind::data, reading) == data && pack(Kind::ack, reading) == ack);
    check(!unpack(Kind::data, ack) && !unpack(Kind::ack, data));
    for (const auto kind : {Kind::data, Kind::ack}) {
        const auto packet = pack(kind, reading);
        check(unpack(kind, packet) == reading);
        for (unsigned i = 0; i < packet.size(); ++i) {
            check(!unpack(kind, std::span{packet}.first(i)));
            for (unsigned bit = 0; bit < 8; ++bit) {
                auto changed = packet;
                changed[i] ^= 1u << bit;
                check(!unpack(kind, changed));
            }
        }
        std::array<std::uint8_t, 21> long_packet{};
        std::copy(packet.begin(), packet.end(), long_packet.begin());
        check(!unpack(kind, long_packet));
        check(!unpack(kind, pack(kind, {0, 1, 0})));
        check(!unpack(kind, pack(kind, {run, 0, 0})));
        check(!unpack(kind, pack(kind, {run, UINT32_MAX, 0})));
    }
}

void restore() {
    const Outbox empty{.run = run};
    const Ledger initial{.run = run};
    check(!ledger(encode(empty)) && !outbox(encode(initial)));
    check(!ledger(encode(Ledger{})) && !outbox(encode(Outbox{})));
    check(!outbox(encode(Outbox{run, 0})));
    check(!outbox(encode(Outbox{run, 1, 9})));
    check(!outbox(encode(Outbox{run, 1, 1, {7, 1}}))); // Dirty unused slot.
    check(!outbox(encode(Outbox{run, UINT32_MAX, 1})));
    check(!ledger(encode(Ledger{run, 0, 0, 1})));
    check(!ledger(encode(Ledger{run, 1, 2, 3})));
    check(!ledger(encode(Ledger{run, 2, 3, 2})));
    check(!ledger(encode(Ledger{run, UINT32_MAX})));
    auto image = encode(initial);
    image.back() = 1;
    check(!ledger(image));
}

void limits() {
    Outbox box{.run = run, .first = UINT32_MAX - 1};
    check(offer(box, 0) && !offer(box, 0));
    const Reading final{run, UINT32_MAX - 1, 0};
    check(front(box) == final && confirm(box, final));
    check(!offer(box, 0) && !front(box) && box.first == UINT32_MAX);
    check(outbox(encode(box)).has_value());
    Ledger last{run, UINT32_MAX - 2, 0, 0};
    check(accept(last, final) == Action::applied);
    check(accept(last, final) == Action::duplicate);
    check(accept(last, {run, UINT32_MAX, 0}) == Action::reject);

    Ledger state{.run = run};
    check(accept(state, {run, 1, UINT32_MAX}) == Action::applied);
    const auto full = encode(state);
    check(accept(state, {run, 1, UINT32_MAX}) == Action::duplicate);
    check(accept(state, {run, 2, 1}) == Action::reject);
    check(encode(state) == full);
    check(accept(state, {run, 2, 0}) == Action::applied);
}

void lost_ack() {
    Outbox box{.run = run};
    Ledger state{.run = run};
    check(!front(box) && !confirm(box, {run, 1, 0}));
    for (unsigned i = 0; i < 8; ++i) {
        check(offer(box, i));
    }
    auto sender = encode(box);
    auto receiver = encode(state);
    check(!offer(box, 8) && encode(box) == sender);
    check(accept(state, {run, 2, 1}) == Action::reject && encode(state) == receiver);

    // Simulate lost data, a reset before receive commit, a lost ACK, and a
    // sender reset before its dequeue commit, for every item in a full queue.
    for (unsigned i = 0; i < 8; ++i) {
        const Reading reading{run, i + 1, i};
        for (unsigned attempt = 0; attempt < 5; ++attempt) {
            const auto saved_box = outbox(sender);
            const auto saved_state = ledger(receiver);
            check(saved_box && saved_state);
            box = *saved_box;
            state = *saved_state;
            check(front(box) == reading);
            const auto packet = pack(Kind::data, *front(box));
            if (attempt == 0) {
                continue;
            }
            const auto input = unpack(Kind::data, packet);
            check(input == reading);
            check(accept(state, *input) == (attempt <= 2 ? Action::applied : Action::duplicate));
            if (attempt == 1) {
                continue;
            }
            receiver = encode(state);
            check(state.sum == i * (i + 1) / 2 && state.last == i + 1);
            if (attempt == 2) {
                continue;
            }
            for (const auto bad : {Reading{run + 1, i + 1, i}, Reading{run, i + 1, i + 1},
                                   Reading{run, i, i}, Reading{run, i + 3, i}}) {
                check(accept(state, bad) == Action::reject && encode(state) == receiver);
                check(!confirm(box, bad) && encode(box) == sender);
            }
            const auto ack = unpack(Kind::ack, pack(Kind::ack, *input));
            check(ack == reading && confirm(box, *ack));
            check(!confirm(box, *ack));
            if (attempt == 4) {
                sender = encode(box);
            }
        }
    }
    check(!front(box) && box.first == 9 && state.last == 8 && state.sum == 28);
    check(offer(box, 7) && front(box) == Reading{run, 9, 7});
    check(accept(state, {run, 9, 7}) == Action::applied && state.sum == 35);
}

}  // namespace

int main() {
    wire();
    restore();
    limits();
    lost_ack();
    std::puts("HaLow delivery passed wire, restore, overflow, loss and reboot checks.");
}
