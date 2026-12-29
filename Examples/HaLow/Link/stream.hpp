#pragma once

#include <cstdint>

namespace stream {

// One connection per call. The absolute timeout includes connect/accept.
// Timing starts once connected. The sender also waits for the application ACK.
// On failure, bytes counts locally sent or verified bytes, never delivery.
struct Result {
    std::uint32_t run{};
    std::uint32_t bytes{};
    std::int64_t elapsed_us{};
    int error{};  // Zero only for the full exchange, otherwise errno.
};

[[nodiscard]] Result send(const char* peer, std::uint32_t run, std::uint32_t bytes = 262144,
                          unsigned timeout_ms = 30000, std::uint16_t port = 42223);

[[nodiscard]] Result receive(const char* local, std::uint32_t bytes = 262144,
                             unsigned timeout_ms = 30000, std::uint16_t port = 42223);

}  // namespace stream
