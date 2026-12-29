#pragma once

#include <freertos/FreeRTOS.h>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstring>

#ifndef TEST_QUEUE_SLOTS
#define TEST_QUEUE_SLOTS 12
#endif
struct Queue {
    std::array<std::array<std::byte, 128>, TEST_QUEUE_SLOTS> slots{};
    std::size_t width{}, head{}, used{};
};

using QueueHandle_t = Queue*;
inline constexpr TickType_t portMAX_DELAY = UINT32_MAX;
inline constexpr int pdPASS = 1;

inline QueueHandle_t xQueueCreate(unsigned capacity, std::size_t width) {
    static Queue queue;
    assert(capacity == queue.slots.size() && width <= queue.slots[0].size());
    queue.width = width;
    return &queue;
}

inline unsigned uxQueueSpacesAvailable(QueueHandle_t queue) {
    return queue->slots.size() - queue->used;
}

inline int xQueueSend(QueueHandle_t queue, const void* value, TickType_t) {
    if (!uxQueueSpacesAvailable(queue)) {
        return 0;
    }
    auto& slot = queue->slots[(queue->head + queue->used++) % queue->slots.size()];
    std::memcpy(slot.data(), value, queue->width);
    return pdPASS;
}

int xQueueReceive(QueueHandle_t, void*, TickType_t);
