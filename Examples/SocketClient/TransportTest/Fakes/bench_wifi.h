#pragma once
#include <selection.hpp>

inline bench::Selection station;
// Start the first snapshot in the middle of an address update.
inline bool selecting = true;
inline std::uint32_t bench_wifi_generation() noexcept {
    return station.generation() | static_cast<unsigned>(selecting);
}
inline std::uint32_t bench_wifi_source() { return station.source(); }
