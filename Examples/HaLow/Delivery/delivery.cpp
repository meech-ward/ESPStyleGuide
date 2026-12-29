#include "delivery.hpp"

#include <algorithm>
#include <limits>

namespace delivery {
namespace {

using Word = std::uint32_t;
constexpr Word exhausted = std::numeric_limits<Word>::max();

bool valid(const Outbox& box) {
    return box.run && box.first && box.used <= box.values.size() && box.used <= exhausted - box.first &&
           std::all_of(box.values.begin() + box.used, box.values.end(), [](Word v) { return v == 0; });
}

bool valid(const Ledger& state) {
    if (!state.run || state.last == exhausted) {
        return false;
    }
    if (!state.last) {
        return !state.value && !state.sum;
    }
    return state.last == 1 ? state.value == state.sum : state.value <= state.sum;
}

bool valid(Reading r) {
    return r.run && r.id && r.id != exhausted;
}

// The packet is five big-endian words. CRC-32/ISO-HDLC covers the first
// four, including the direction marker. It detects damage, not forgery.
Word marker(Kind kind) {
    switch (kind) {
        case Kind::data: return 0x44415431; // DAT1
        case Kind::ack: return 0x41434b31;  // ACK1
    }
    return 0;
}

Word crc32(std::span<const std::uint8_t> bytes) {
    Word crc = 0xffffffff;
    for (const auto byte : bytes) {
        crc ^= byte;
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320u : 0u);
        }
    }
    return ~crc;
}

void put(Packet& packet, unsigned offset, Word value) {
    for (unsigned i = 0; i < 4; ++i) {
        packet[offset + i] = static_cast<std::uint8_t>(value >> (24 - 8 * i));
    }
}

Word get(std::span<const std::uint8_t> bytes, unsigned offset) {
    Word value{};
    for (unsigned i = 0; i < 4; ++i) {
        value = (value << 8) | bytes[offset + i];
    }
    return value;
}

}  // namespace

// The storage adapter protects the whole image with a version and CRC.
// Use explicit words here so padding and structure layout never reach flash.
Image encode(const Outbox& box) {
    Image image{static_cast<Word>(Role::sender), box.run, box.first, box.used};
    std::copy(box.values.begin(), box.values.end(), image.begin() + 4);
    return image;
}

Image encode(const Ledger& state) {
    return {static_cast<Word>(Role::receiver), state.run, state.last, state.value, state.sum};
}

std::optional<Outbox> outbox(const Image& image) {
    if (image[0] != static_cast<Word>(Role::sender)) {
        return std::nullopt;
    }
    Outbox box{.run = image[1], .first = image[2], .used = image[3]};
    std::copy(image.begin() + 4, image.end(), box.values.begin());
    if (!valid(box)) {
        return std::nullopt;
    }
    return box;
}

std::optional<Ledger> ledger(const Image& image) {
    const Ledger state{image[1], image[2], image[3], image[4]};
    if (!valid(state) || encode(state) != image) {
        return std::nullopt;
    }
    return state;
}

bool offer(Outbox& box, Word value) {
    if (!valid(box) || box.used == box.values.size() || box.first + box.used == exhausted) {
        return false;
    }
    box.values[box.used++] = value;
    return true;
}

std::optional<Reading> front(const Outbox& box) {
    if (!valid(box) || !box.used) {
        return std::nullopt;
    }
    return Reading{box.run, box.first, box.values[0]};
}

bool confirm(Outbox& box, Reading ack) {
    if (front(box) != ack) {
        return false;
    }
    // Eight slots keep this shift bounded and the persistent format simple.
    std::move(box.values.begin() + 1, box.values.begin() + box.used, box.values.begin());
    box.values[--box.used] = 0;
    ++box.first;
    return true;
}

Action accept(Ledger& state, Reading r) {
    if (!valid(state) || !valid(r) || state.run != r.run) {
        return Action::reject;
    }
    // Only the front can be retried. Check it before testing sum overflow.
    if (r.id == state.last && r.value == state.value) {
        return Action::duplicate;
    }
    if (r.id != state.last + 1 || r.value > exhausted - state.sum) {
        return Action::reject;
    }
    state.last = r.id;
    state.value = r.value;
    state.sum += r.value;
    return Action::applied;
}

Packet pack(Kind kind, Reading r) {
    Packet packet{};
    put(packet, 0, marker(kind));
    put(packet, 4, r.run);
    put(packet, 8, r.id);
    put(packet, 12, r.value);
    put(packet, 16, crc32(std::span{packet}.first<16>()));
    return packet;
}

std::optional<Reading> unpack(Kind kind, std::span<const std::uint8_t> bytes) {
    if (bytes.size() != Packet{}.size() || !marker(kind) || get(bytes, 0) != marker(kind) ||
        get(bytes, 16) != crc32(bytes.first<16>())) {
        return std::nullopt;
    }
    const Reading reading{get(bytes, 4), get(bytes, 8), get(bytes, 12)};
    if (!valid(reading)) {
        return std::nullopt;
    }
    return reading;
}

}  // namespace delivery
