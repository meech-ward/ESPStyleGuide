#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <span>

namespace delivery {

enum class Role : std::uint32_t { sender = 1, receiver = 2 };

struct Reading {
    std::uint32_t run{};
    std::uint32_t id{};
    std::uint32_t value{};
    bool operator==(const Reading&) const = default;
};

// Initialize both ends with the same nonzero run. IDs start at one.
// UINT32_MAX is reserved for the exhausted, empty queue's next ID.
struct Outbox {
    std::uint32_t run{};
    std::uint32_t first{1};
    std::uint32_t used{};
    std::array<std::uint32_t, 8> values{};
};

struct Ledger {
    std::uint32_t run{};
    std::uint32_t last{};
    std::uint32_t value{};
    std::uint32_t sum{};
};

using Image = std::array<std::uint32_t, 12>;
[[nodiscard]] Image encode(const Outbox&);
[[nodiscard]] Image encode(const Ledger&);
[[nodiscard]] std::optional<Outbox> outbox(const Image&);
[[nodiscard]] std::optional<Ledger> ledger(const Image&);

// Advance a copy, persist it, then publish it. Only one reading is in flight.
[[nodiscard]] bool offer(Outbox&, std::uint32_t value);
[[nodiscard]] std::optional<Reading> front(const Outbox&);
[[nodiscard]] bool confirm(Outbox&, Reading);

enum class Action { applied, duplicate, reject };
[[nodiscard]] Action accept(Ledger&, Reading);

enum class Kind { data, ack };
using Packet = std::array<std::uint8_t, 20>;
[[nodiscard]] Packet pack(Kind, Reading);
[[nodiscard]] std::optional<Reading> unpack(Kind, std::span<const std::uint8_t>);

}  // namespace delivery
