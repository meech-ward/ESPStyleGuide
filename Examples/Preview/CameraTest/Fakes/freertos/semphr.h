#pragma once

#include <cassert>

// The simulated calls run serially. Catch a reader re-entering a held lock.
struct StaticSemaphore_t {};
using SemaphoreHandle_t = StaticSemaphore_t*;
inline constexpr unsigned portMAX_DELAY = 0xffffffffu;
inline bool locked{};

inline SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t* storage) {
    return storage;
}

inline void xSemaphoreTake(SemaphoreHandle_t handle, unsigned) {
    assert(handle && !locked);
    locked = true;
}

inline void xSemaphoreGive(SemaphoreHandle_t handle) {
    assert(handle && locked);
    locked = false;
}
