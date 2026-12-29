#pragma once

#include "history.hpp"

#include <cstdint>
#include <optional>

namespace ble_latest {

// Start once after Wi-Fi and NVS. The nonzero nonce identifies this boot.
void start(std::uint32_t nonce);

// One sampler task. Pass the latest good reading even on a subsequent error.
// Replaces any pending update without waiting for a subscriber or the radio.
void update(std::optional<history::Sample> item, int error);

}  // namespace ble_latest
