#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace wnb {

using Mac = std::array<unsigned char, 6>;

struct Link {
    Mac local;
    Mac peer;
    std::uint32_t run;
};

struct Packet {
    std::array<char, 128> bytes{};
    std::size_t size{};
};

[[nodiscard]] constexpr std::size_t frame_size(unsigned seq) {
    constexpr std::array<std::size_t, 5> sizes{24, 48, 64, 96, 128};
    if (seq == 0 || seq > 20) {
        return 0;
    }
    return sizes[(seq - 1) % sizes.size()];
}

namespace detail {

// This TX-AH firmware replaces the outbound '00' type with 'HI' on receipt.
inline std::array<char, 24> prefix(const Link& link, unsigned seq, bool reply, bool receiving) {
    const auto& destination = receiving ? link.local : link.peer;
    const auto& source = receiving ? link.peer : link.local;
    std::array<char, 24> bytes{};
    std::copy(destination.begin(), destination.end(), bytes.begin());
    std::copy(source.begin(), source.end(), bytes.begin() + 6);
    bytes[12] = receiving ? 'H' : '0';
    bytes[13] = receiving ? 'I' : '0';
    bytes[14] = reply ? 'R' : 'Q';
    bytes[15] = '1';
    bytes[16] = static_cast<char>(link.run >> 24);
    bytes[17] = static_cast<char>(link.run >> 16);
    bytes[18] = static_cast<char>(link.run >> 8);
    bytes[19] = static_cast<char>(link.run);
    bytes[20] = static_cast<char>(seq);
    bytes[21] = '\0';
    bytes[22] = '\r';
    bytes[23] = '\n';
    return bytes;
}

// A receiver that treats the frame as text will see a fake command response.
constexpr char pattern(std::size_t offset) {
    constexpr std::string_view text = "\r\nOK\r\n+RXDATA:24\r\n";
    if (offset < text.size()) {
        return text[offset];
    }
    return static_cast<char>((offset - text.size()) * 37);
}

}  // namespace detail

[[nodiscard]] inline Packet make_packet(const Link& link, unsigned seq, bool reply) {
    Packet packet{};
    if (!link.run || !frame_size(seq)) {
        return packet;
    }
    packet.size = frame_size(seq);
    const auto head = detail::prefix(link, seq, reply, false);
    std::copy(head.begin(), head.end(), packet.bytes.begin());
    for (std::size_t i = head.size(); i < packet.size; ++i) {
        packet.bytes[i] = detail::pattern(i - head.size());
    }
    return packet;
}

[[nodiscard]] inline bool matches(std::string_view received, const Link& link, unsigned seq, bool reply) {
    if (!link.run || received.empty() || received.size() != frame_size(seq)) {
        return false;
    }
    const auto head = detail::prefix(link, seq, reply, true);
    if (!std::equal(head.begin(), head.end(), received.begin())) {
        return false;
    }
    for (std::size_t i = head.size(); i < received.size(); ++i) {
        if (received[i] != detail::pattern(i - head.size())) {
            return false;
        }
    }
    return true;
}

}  // namespace wnb
