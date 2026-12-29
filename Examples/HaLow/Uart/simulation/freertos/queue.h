#pragma once
using QueueHandle_t = void*;
inline int xQueueReceive(QueueHandle_t, void*, unsigned) {
    return 0; // No driver errors injected.
}
