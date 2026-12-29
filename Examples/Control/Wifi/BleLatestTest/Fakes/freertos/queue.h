#pragma once

#include <cassert>
#include <cstddef>
#include <cstring>

struct Slot {
    std::byte bytes[128];
    std::size_t size;
    bool pending;
};

using QueueHandle_t = Slot*;
inline constexpr int pdPASS = 1;

inline QueueHandle_t xQueueCreate(unsigned length, std::size_t size) {
    static Slot slot{};
    assert(length == 1 && size && size <= sizeof(slot.bytes));
    slot.size = size;
    return &slot;
}

inline int xQueueOverwrite(QueueHandle_t slot, const void* value) {
    std::memcpy(slot->bytes, value, slot->size);
    slot->pending = true;
    return pdPASS;
}

inline int xQueuePeek(QueueHandle_t slot, void* value, unsigned wait) {
    assert(wait == 0);
    if (!slot->pending) {
        return 0;
    }
    std::memcpy(value, slot->bytes, slot->size);
    return pdPASS;
}

inline int xQueueReceive(QueueHandle_t slot, void* value, unsigned wait) {
    const int result = xQueuePeek(slot, value, wait);
    slot->pending = false;
    return result;
}
