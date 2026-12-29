#pragma once

namespace room {

// Separate from settings storage and sensor health. The state is a
// firmware-owned string literal, never received from a peer.
struct OutboxStatus {
    const char* state{"volatile"};
    unsigned inbox_full{};
    unsigned flash_full{};
    unsigned unavailable{};
};

}  // namespace room
