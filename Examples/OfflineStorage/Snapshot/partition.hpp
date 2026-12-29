#pragma once

#include <array>
#include <cstdint>

namespace snapshot {

// Only this host-side copy receives the ring's recovery and acknowledgement writes.
inline std::array<std::uint8_t, 0x40000> image;

}  // namespace snapshot
