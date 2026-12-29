#pragma once
#include <cassert>
using portMUX_TYPE = bool;
inline constexpr bool portMUX_INITIALIZER_UNLOCKED = false;
inline bool locked{};
inline void portENTER_CRITICAL(bool* lock) {
    assert(!*lock && !locked);
    *lock = locked = true;
}
inline void portEXIT_CRITICAL(bool* lock) {
    assert(*lock && locked);
    *lock = locked = false;
}
