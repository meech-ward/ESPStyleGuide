#pragma once

#include <host/ble_hs.h>

#include <cstdint>
#include <string_view>

namespace bench {
void initialize_role();
void start_role(std::uint8_t own_address_type);
void command(std::string_view line);
void report(const char* role, const char* identity);
}  // namespace bench
