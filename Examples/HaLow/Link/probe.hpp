#pragma once

#include <cstdint>

namespace probe {

// Each full local send ends in a match or a loss. Receive errors are also
// losses. A failed send adds an error without adding a sent packet.
struct Summary {
    unsigned sent{};
    unsigned matched{};
    unsigned lost{};
    unsigned ignored{};
    unsigned errors{};
    int error{}; // Last errno, zero if all socket operations succeeded.
};

// One socket and one outstanding request per run. Pass a fresh run ID for
// each burst, including after a reconnect. The ID provides no authentication.
[[nodiscard]] Summary measure(const char* peer, std::uint32_t run, unsigned count = 20,
                              unsigned timeout_ms = 750, unsigned gap_ms = 100,
                              std::uint16_t port = 42222);

// Call on the AP worker. Zero duration serves until reset or socket failure.
// Returns zero after a bounded session, otherwise errno.
[[nodiscard]] int serve(std::uint16_t port = 42222, const char* local = "0.0.0.0",
                        unsigned duration_ms = 0);

}  // namespace probe
