#pragma once

#include <array>
#include <cstdint>
#include <cstring>

// Only the fields used by the central. Target builds check the real ABI.
struct ble_uuid_t { std::uint8_t bytes[16]; };
struct ble_uuid128_t { ble_uuid_t u; };
#define BLE_UUID128_INIT(...) {{{__VA_ARGS__}}}
struct ble_addr_t { unsigned id; };
#ifndef TEST_MBUF_BYTES
#define TEST_MBUF_BYTES 20
#endif
using os_mbuf = std::array<std::uint8_t, TEST_MBUF_BYTES>;

inline unsigned OS_MBUF_PKTLEN(const os_mbuf* buffer) { return buffer->size(); }
inline int os_mbuf_copydata(const os_mbuf* buffer, int, std::size_t length, void* data) {
    std::memcpy(data, buffer->data(), length);
    return 0;
}
inline int ble_uuid_cmp(const ble_uuid_t* a, const ble_uuid_t* b) {
    return std::memcmp(a, b, sizeof(*a));
}
inline unsigned ble_uuid_u16(const ble_uuid_t*) { return 0x2902; }

enum {
    BLE_HS_CONN_HANDLE_NONE = 0xffff, BLE_HS_EALREADY = 2, BLE_HS_ENOENT = 5, BLE_HS_ENOMEM = 6,
    BLE_HS_ENOTCONN = 7, BLE_HS_EAPP = 9, BLE_HS_EBADDATA = 10, BLE_HS_ETIMEOUT = 13,
    BLE_HS_EDONE = 14, BLE_HS_ENOTSYNCED = 22, BLE_ERR_REM_USER_CONN_TERM = 19,
    BLE_GAP_EVENT_DISC, BLE_GAP_EVENT_DISC_COMPLETE, BLE_GAP_EVENT_CONNECT,
    BLE_GAP_EVENT_DISCONNECT, BLE_GAP_EVENT_NOTIFY_RX, BLE_HCI_ADV_RPT_EVTYPE_ADV_IND,
    BLE_GATT_CHR_PROP_READ = 2, BLE_GATT_CHR_PROP_NOTIFY = 16, BLE_GATT_DSC_CLT_CFG_UUID16 = 0x2902,
    BLE_ERR_CONN_TERM_LOCAL = 22, BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN = 13
};

struct ble_gap_disc_params { unsigned passive, filter_duplicates, itvl, window; };
struct ble_gap_conn_params { unsigned scan_itvl, scan_window, itvl_min, itvl_max, supervision_timeout; };
struct ble_gap_conn_desc { std::uint16_t conn_handle; };
struct ble_hs_adv_fields {
    const ble_uuid128_t* uuids128;
    unsigned num_uuids128;
    const std::uint8_t* name;
    unsigned name_len, name_is_complete;
};
struct ble_gap_event {
    int type;
    struct { int event_type; const std::uint8_t* data; unsigned length_data; ble_addr_t addr; } disc;
    struct { int reason; } disc_complete;
    struct { int status; std::uint16_t conn_handle; } connect;
    struct { int reason; ble_gap_conn_desc conn; } disconnect;
    struct { std::uint16_t attr_handle; os_mbuf* om; } notify_rx;
};
using ble_gap_disc_desc = decltype(ble_gap_event::disc);
inline int BLE_HS_HCI_ERR(int value) { return value ? 0x200 + value : 0; }
inline int BLE_HS_ATT_ERR(int value) { return value ? 0x100 + value : 0; }

struct ble_gatt_error { int status; };
struct ble_gatt_svc { std::uint16_t start_handle, end_handle; };
struct ble_gatt_chr { unsigned properties; std::uint16_t val_handle; };
struct ble_gatt_dsc { ble_uuid128_t uuid; std::uint16_t handle; };
struct ble_gatt_attr { os_mbuf* om; };
struct HostConfig { void (*reset_cb)(int); };
inline HostConfig ble_hs_cfg{};

using Gap = int (*)(ble_gap_event*, void*);
using Result = int (*)(std::uint16_t, const ble_gatt_error*, ble_gatt_attr*, void*);
using Service = int (*)(std::uint16_t, const ble_gatt_error*, const ble_gatt_svc*, void*);
using Characteristic = int (*)(std::uint16_t, const ble_gatt_error*, const ble_gatt_chr*, void*);
using Descriptor = int (*)(std::uint16_t, const ble_gatt_error*, std::uint16_t, const ble_gatt_dsc*, void*);

int ble_hs_adv_parse_fields(ble_hs_adv_fields*, const std::uint8_t*, unsigned);
int ble_hs_id_infer_auto(int, std::uint8_t*);
int ble_hs_synced();
int ble_gap_disc(std::uint8_t, int, const ble_gap_disc_params*, Gap, void*);
int ble_gap_disc_active();
int ble_gap_disc_cancel();
int ble_gap_connect(std::uint8_t, const ble_addr_t*, int, const ble_gap_conn_params*, Gap, void*);
int ble_gap_conn_active();
int ble_gap_conn_cancel();
int ble_gap_conn_find_by_addr(const ble_addr_t*, ble_gap_conn_desc*);
int ble_gap_conn_find(std::uint16_t, ble_gap_conn_desc*);
int ble_gap_terminate(std::uint16_t, int);
int ble_gattc_disc_svc_by_uuid(std::uint16_t, const ble_uuid_t*, Service, void*);
int ble_gattc_disc_chrs_by_uuid(std::uint16_t, std::uint16_t, std::uint16_t, const ble_uuid_t*,
                               Characteristic, void*);
int ble_gattc_disc_all_dscs(std::uint16_t, std::uint16_t, std::uint16_t, Descriptor, void*);
int ble_gattc_write_flat(std::uint16_t, std::uint16_t, const void*, unsigned, Result, void*);
int ble_gattc_read(std::uint16_t, std::uint16_t, Result, void*);
