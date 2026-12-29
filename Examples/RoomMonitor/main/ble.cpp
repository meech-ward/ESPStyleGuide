#include "ble.hpp"
#include "ble_wire.hpp"
#include "service.hpp"

#include <esp_timer.h>
#ifdef ROOM_RETRY_TRACE
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#endif
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <services/gap/ble_svc_gap.h>
#include <services/gatt/ble_svc_gatt.h>

#include <cstdio>

namespace room {
namespace {

// One connection, one serialized NimBLE host. Service synchronizes with the
// other callers. No pointers into ATT buffers survive the access callback.
Service* monitor{};
std::uint16_t active = BLE_HS_CONN_HANDLE_NONE;
ble_npl_callout retry{};

int access(std::uint16_t connection, std::uint16_t, ble_gatt_access_ctxt* ctx, void*) {
    if (active == BLE_HS_CONN_HANDLE_NONE || connection != active) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    if (ctx->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        const auto bytes = ble::status(monitor->snapshot(), esp_timer_get_time() / 1000);
        return os_mbuf_append(ctx->om, bytes.data(), bytes.size()) == 0
            ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    if (ctx->op != BLE_GATT_ACCESS_OP_WRITE_CHR) {
        return BLE_ATT_ERR_UNLIKELY;
    }

    // Write-with-response means the edit finished. Measure synchronous NVS
    // time before deciding whether a separate asynchronous protocol is needed.
    const auto began = esp_timer_get_time();
    const auto result = ble::write(*monitor, ctx->om);
    const auto elapsed = esp_timer_get_time() - began;
#ifdef ROOM_RETRY_TRACE
    std::printf("BLE edit att=%d service_us=%lld stack=%u\n", result, elapsed,
                unsigned(uxTaskGetStackHighWaterMark(nullptr)));
#else
    std::printf("BLE edit att=%d service_us=%lld\n", result, elapsed);
#endif
    return result;
}

const ble_gatt_chr_def characteristics[] = {
    {.uuid = &ble::setting_id.u, .access_cb = access, .arg = nullptr,
     .descriptors = nullptr, .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE,
     .min_key_size = 0, .val_handle = nullptr, .cpfd = nullptr},
    {},
};

const ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &ble::service_id.u,
     .includes = nullptr, .characteristics = characteristics},
    {},
};

void advertise(ble_npl_event*);

int gap(ble_gap_event* event, void*) {
    switch (event->type) {
        case BLE_GAP_EVENT_CONNECT:
            if (!event->connect.status) {
                active = event->connect.conn_handle;
                std::puts("BLE connected");
                break;
            }
            advertise(nullptr);
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == active) {
                active = BLE_HS_CONN_HANDLE_NONE;
                std::printf("BLE down reason=%d\n", event->disconnect.reason);
                advertise(nullptr);
            }
            break;
        case BLE_GAP_EVENT_ADV_COMPLETE:
            advertise(nullptr);
            break;
    }
    return 0;
}

void advertise(ble_npl_event*) {
    if (active != BLE_HS_CONN_HANDLE_NONE || !ble_hs_synced() || ble_gap_adv_active()) {
        return;
    }
    std::uint8_t own{};
    int rc = ble_hs_util_ensure_addr(0);
    if (!rc) {
        rc = ble_hs_id_infer_auto(0, &own);
    }
    ble_hs_adv_fields fields{};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &ble::service_id;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    fields.name = reinterpret_cast<const std::uint8_t*>(ble::name);
    fields.name_len = sizeof(ble::name) - 1;
    fields.name_is_complete = 1;
    if (!rc) {
        rc = ble_gap_adv_set_fields(&fields);
    }
    if (!rc) {
        ble_gap_adv_params params{};
        params.conn_mode = BLE_GAP_CONN_MODE_UND;
        params.disc_mode = BLE_GAP_DISC_MODE_GEN;
        rc = ble_gap_adv_start(own, nullptr, BLE_HS_FOREVER, &params, gap, nullptr);
    }
    if (rc) {
        const auto scheduled = ble_npl_callout_reset(&retry, ble_npl_time_ms_to_ticks32(500));
        std::printf("BLE advertise error=%d timer=%d\n", rc, int(scheduled));
    }
}

void host(void*) {
    nimble_port_run();
    nimble_port_freertos_deinit();
}

}  // namespace

esp_err_t start_ble(Service& service) {
    // One startup owner. Even partial initialization can register callbacks.
    if (monitor) {
        return ESP_ERR_INVALID_STATE;
    }
    monitor = &service;
    if (const auto result = nimble_port_init(); result != ESP_OK) {
        return result;
    }
    ble_svc_gap_init();
    ble_svc_gatt_init();
    if (ble_svc_gap_device_name_set(ble::name) || ble_gatts_count_cfg(services) ||
        ble_gatts_add_svcs(services)) {
        return ESP_FAIL;
    }
    if (ble_npl_callout_init(&retry, nimble_port_get_dflt_eventq(), advertise, nullptr)) {
        return ESP_FAIL;
    }
    ble_hs_cfg.reset_cb = [](int reason) {
        active = BLE_HS_CONN_HANDLE_NONE;
        std::printf("BLE reset reason=%d\n", reason);
    };
    ble_hs_cfg.sync_cb = [] { advertise(nullptr); };
    // IDF 6.1.1's void wrapper aborts when the host task cannot start.
    return esp_nimble_enable(reinterpret_cast<void*>(host));
}

}  // namespace room
