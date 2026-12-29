#pragma once

#include <array>
#include <charconv>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <system_error>

namespace pairlab {
inline constexpr unsigned count = 8, attempts = 3;

enum class Kind : std::uint8_t { request = 1, ack = 2 };
using Frame = std::array<std::uint8_t, 12>;

struct Packet {
    Kind kind;
    std::uint32_t run;  // Public nonce to distinguish separate runs.
    unsigned seq;
};

[[nodiscard]] constexpr bool valid_numbers(std::uint32_t run, std::uint32_t seq) {
    return run != 0 && seq >= 1 && seq <= count;
}

// WL, version, kind, then two 32-bit unsigned integers in network byte order.
[[nodiscard]] constexpr Frame encode(Packet p) {
    Frame frame{'W', 'L', 1, static_cast<std::uint8_t>(p.kind)};
    for (unsigned i = 0; i < 4; ++i) {
        const auto shift = 24 - 8 * i;
        frame[4 + i] = static_cast<std::uint8_t>(p.run >> shift);
        frame[8 + i] = static_cast<std::uint8_t>(p.seq >> shift);
    }
    return frame;
}

[[nodiscard]] constexpr std::optional<Packet> decode(std::span<const std::uint8_t> bytes) {
    if (bytes.size() != Frame{}.size() || bytes[0] != 'W' || bytes[1] != 'L' || bytes[2] != 1) {
        return std::nullopt;
    }
    const auto kind = static_cast<Kind>(bytes[3]);
    if (kind != Kind::request && kind != Kind::ack) {
        return std::nullopt;
    }
    std::uint32_t run = 0;
    std::uint32_t seq = 0;
    for (unsigned i = 0; i < 4; ++i) {
        run = (run << 8) | bytes[4 + i];
        seq = (seq << 8) | bytes[8 + i];
    }
    if (!valid_numbers(run, seq)) {
        return std::nullopt;
    }
    return Packet{kind, run, seq};
}

enum class Decision { ignore, deliver, repeat };

class Receiver {
public:
    explicit constexpr Receiver(std::uint32_t run) : run_(run) {}

    [[nodiscard]] constexpr Decision accept(Packet p) {
        if (p.kind != Kind::request || p.run != run_ || !valid_numbers(p.run, p.seq)) {
            return Decision::ignore;
        }
        if (p.seq == delivered_) {
            return Decision::repeat;  // Re-ACK even the final packet if its ACK was lost.
        }
        if (p.seq != delivered_ + 1) {
            return Decision::ignore;
        }
        ++delivered_;
        return Decision::deliver;
    }

    [[nodiscard]] constexpr unsigned delivered() const {
        return delivered_;
    }

private:
    std::uint32_t run_;
    unsigned delivered_ = 0;
};

[[nodiscard]] constexpr bool matches_ack(Packet p, std::uint32_t run, unsigned seq) {
    return p.kind == Kind::ack && p.run == run && p.seq == seq && valid_numbers(run, seq);
}

enum class Role { send, listen, drop };

struct Command {
    Role role;
    std::uint32_t run;
};

[[nodiscard]] constexpr std::optional<Command> parse(std::string_view line) {
    Role role;
    if (line.starts_with("SEND ")) {
        role = Role::send;
        line.remove_prefix(5);
    } else if (line.starts_with("LISTEN ")) {
        role = Role::listen;
        line.remove_prefix(7);
    } else if (line.starts_with("DROP ")) {
        role = Role::drop;
        line.remove_prefix(5);
    } else {
        return std::nullopt;
    }
    if (line.size() != 8 || line.find_first_of("ABCDEF") != std::string_view::npos) {
        return std::nullopt;
    }
    std::uint32_t run{};
    const auto end = line.data() + line.size();
    const auto result = std::from_chars(line.data(), end, run, 16);
    if (result.ec != std::errc{} || result.ptr != end || run == 0) {
        return std::nullopt;
    }
    return Command{role, run};
}
}  // namespace pairlab
