#pragma once

#include <charconv>
#include <cstdio>
#if defined(USE_FORMAT) || defined(HOST_CHECK)
#include <format>
#endif

namespace decimal {

// Each formatter receives a buffer large enough for a 32-bit unsigned integer
// and a terminator. The code in main.cpp consumes only the written characters.
using Buffer = char[11];
static_assert(sizeof(unsigned) == 4);

inline int chars(unsigned value, Buffer& buffer) {
    const auto [end, ec] = std::to_chars(buffer, buffer + 10, value);
    if (ec != std::errc{}) return -1;
    *end = '\0';
    return static_cast<int>(end - buffer);
}

inline int print(unsigned value, Buffer& buffer) {
    return std::snprintf(buffer, sizeof buffer, "%u", value);
}

#if defined(USE_FORMAT) || defined(HOST_CHECK)
inline int format(unsigned value, Buffer& buffer) {
    const auto result = std::format_to_n(buffer, 10, "{}", value);
    *result.out = '\0';
    return static_cast<int>(result.size);
}
#endif

}  // namespace decimal
