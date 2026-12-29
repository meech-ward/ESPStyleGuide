#pragma once

#include <cstdint>
#include <string_view>

namespace bench {
[[nodiscard]] bool try_initialize_role();
[[nodiscard]] bool try_start_role(std::uint8_t address_type);
[[nodiscard]] bool try_command(std::string_view line);

// Called by the AirBle worker. The queue can still receive events while
// this snapshot is being copied, so drops is a sampled counter.
void observe(unsigned subscriptions, unsigned notifications, unsigned sequence,
             unsigned drops, unsigned stack_left);
}  // namespace bench
