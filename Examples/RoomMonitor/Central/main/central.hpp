#pragma once

#include <cstdint>
#include <string_view>

namespace peer {
void initialize();
void start(std::uint8_t address_type);
void tick();
void identify(const char* target, bool linked);
[[nodiscard]] bool command(std::string_view line);
}  // namespace peer
