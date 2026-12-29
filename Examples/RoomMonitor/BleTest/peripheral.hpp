#pragma once

// Add the missing pieces to BleLatestTest's NimBLE fake. Include before both
// translation units so the production peripheral builds without test branches.
#include <host/ble_hs.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>

constexpr int BLE_GATT_CHR_F_WRITE = 8;
enum { BLE_GATT_ACCESS_OP_WRITE_CHR = 7,
       BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN = 13 };

unsigned OS_MBUF_PKTLEN(const os_mbuf*);
int os_mbuf_copydata(const os_mbuf*, int, int, void*);
int ble_hs_synced();
int ble_gap_adv_active();

struct ble_npl_callout {
    void (*fire)(ble_npl_event*);
};
int ble_npl_callout_init(ble_npl_callout*, ble_npl_eventq*, void (*)(ble_npl_event*), void*);
int ble_npl_callout_reset(ble_npl_callout*, unsigned);
inline unsigned ble_npl_time_ms_to_ticks32(unsigned ms) { return pdMS_TO_TICKS(ms); }
