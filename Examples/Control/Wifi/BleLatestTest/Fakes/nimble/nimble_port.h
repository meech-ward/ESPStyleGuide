#pragma once

#include <freertos/FreeRTOS.h>

struct ble_npl_event { void (*dispatch)(); };
struct ble_npl_eventq {};
inline int nimble_port_init() { return 0; }
inline ble_npl_eventq* nimble_port_get_dflt_eventq() {
    static ble_npl_eventq queue;
    return &queue;
}
ble_npl_event* ble_npl_eventq_get(ble_npl_eventq*, TickType_t);
inline void ble_npl_event_run(ble_npl_event* event) { event->dispatch(); }
