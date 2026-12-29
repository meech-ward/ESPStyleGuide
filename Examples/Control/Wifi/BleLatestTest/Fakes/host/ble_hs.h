#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

struct ble_uuid_t { std::uint8_t bytes[16]; };
struct ble_uuid128_t { ble_uuid_t u; };
#define BLE_UUID128_INIT(...) {{{__VA_ARGS__}}}

enum {
    BLE_HS_CONN_HANDLE_NONE = 0xffff, BLE_HS_FOREVER = -1, BLE_HS_ENOMEM = 6,
    BLE_GATT_ACCESS_OP_READ_CHR = 1, BLE_ATT_ERR_UNLIKELY, BLE_ATT_ERR_INSUFFICIENT_RES,
    BLE_GATT_CHR_F_READ = 1, BLE_GATT_CHR_F_NOTIFY = 2, BLE_GATT_SVC_TYPE_PRIMARY,
    BLE_HS_ADV_F_DISC_GEN = 1, BLE_HS_ADV_F_BREDR_UNSUP = 2,
    BLE_GAP_CONN_MODE_UND, BLE_GAP_DISC_MODE_GEN, BLE_GAP_EVENT_CONNECT,
    BLE_GAP_EVENT_SUBSCRIBE, BLE_GAP_EVENT_DISCONNECT, BLE_GAP_EVENT_ADV_COMPLETE
};

using os_mbuf = std::array<std::uint8_t, 20>;
struct ble_gatt_access_ctxt { int op; os_mbuf* om; };
struct ble_gatt_chr_def {
    const ble_uuid_t* uuid;
    int (*access_cb)(std::uint16_t, std::uint16_t, ble_gatt_access_ctxt*, void*);
    void* arg;
    void* descriptors;
    unsigned flags;
    unsigned min_key_size;
    std::uint16_t* val_handle;
    void* cpfd;
};
struct ble_gatt_svc_def {
    unsigned type;
    const ble_uuid_t* uuid;
    void* includes;
    const ble_gatt_chr_def* characteristics;
};
struct ble_hs_adv_fields {
    unsigned flags;
    const ble_uuid128_t* uuids128;
    unsigned num_uuids128, uuids128_is_complete;
    const std::uint8_t* name;
    unsigned name_len, name_is_complete;
};
struct ble_gap_adv_params { unsigned conn_mode, disc_mode, itvl_min, itvl_max; };
struct ble_gap_event {
    int type;
    struct { int status; std::uint16_t conn_handle; } connect;
    struct { std::uint16_t conn_handle, attr_handle; bool cur_notify; } subscribe;
    struct { struct { std::uint16_t conn_handle; } conn; int reason; } disconnect;
    struct { int reason; } adv_complete;
};
using Gap = int (*)(ble_gap_event*, void*);
struct HostConfig { void (*sync_cb)(); void (*reset_cb)(int); };
inline HostConfig ble_hs_cfg{};

int os_mbuf_append(os_mbuf*, const void*, std::size_t);
os_mbuf* ble_hs_mbuf_from_flat(const void*, std::size_t);
int ble_gatts_notify_custom(std::uint16_t, std::uint16_t, os_mbuf*);
int ble_gap_adv_set_fields(const ble_hs_adv_fields*);
int ble_gap_adv_start(std::uint8_t, void*, int, const ble_gap_adv_params*, Gap, void*);
int ble_gatts_add_svcs(const ble_gatt_svc_def*);
inline int ble_gatts_count_cfg(const ble_gatt_svc_def*) { return 0; }
inline int ble_hs_id_infer_auto(int, std::uint8_t*) { return 0; }
