#include "device.hpp"
#include "../../Control/Ble/main/bench.hpp"
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <services/gap/ble_svc_gap.h>
#include <services/gatt/ble_svc_gatt.h>
#include <cstdio>
#include <cstdlib>

namespace light {
namespace {
// All NimBLE callbacks are serialized on its host task. No queued write or
// borrowed BLE buffer survives this callback.
Link link;
const char* name;
// NPL and host status numbers aren't esp_err_t values. A broken
// service definition or event queue is fatal to this demonstration.
void require_setup(const char* operation, int status) {
    if (status != 0) {
        std::printf("LIGHT BLE setup failed operation=%s status=%d\n", operation, status);
        std::abort();
    }
}

ble_npl_callout retry;
#if CONFIG_LIGHT_EXPERIMENT
ble_npl_callout reset_host;
bool scheduled{};

void trigger_reset(ble_npl_event*) {
    std::puts("TEST scheduling NimBLE host reset");
    ble_hs_sched_reset(BLE_HS_ECONTROLLER);
}
#endif

int access(std::uint16_t handle, std::uint16_t, ble_gatt_access_ctxt* ctx, void*) {
    const auto received = now();
    if (!link.matches(handle)) {
        return bench::stale;
    }
    if (ctx->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        const auto [s, lit] = observe();
        const bench::Status status{
            static_cast<std::uint8_t>(100 + s.percent()), lit,
            static_cast<std::uint8_t>(s.drops), static_cast<std::uint8_t>(s.cutoffs),
            static_cast<std::uint8_t>(s.expiries), static_cast<std::uint8_t>(s.age_at_expiry),
            static_cast<std::uint8_t>(s.age_at_expiry >> 8)};
        return os_mbuf_append(ctx->om, status.data(), status.size()) == 0
            ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    bench::Write data{};
    if (ctx->op != BLE_GATT_ACCESS_OP_WRITE_CHR || OS_MBUF_PKTLEN(ctx->om) != data.size() ||
        os_mbuf_copydata(ctx->om, 0, data.size(), data.data())) {
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }
    const auto input = bench::decode(data);
    const auto applied = set(link.peer(), input, received);
    if (applied) {
#if CONFIG_LIGHT_EXPERIMENT
        // Allow the ATT reply to leave first. Only the bench profile has
        // this trigger and it is armed once per boot.
        if (!scheduled && input.sequence == 77 && input.percent == 73) {
            scheduled = true;
            require_setup("reset_timer", ble_npl_callout_reset(&reset_host, ble_npl_time_ms_to_ticks32(110)));
        }
#endif
        return 0;
    }
    switch (applied.error()) {
        case control::Rejection::out_of_order: return bench::bad_sequence;
        case control::Rejection::out_of_range: return bench::bad_percent;
        case control::Rejection::busy: return bench::busy;
        default: return bench::stale;
    }
}

constexpr ble_gatt_chr_def dial[] = {
    {.uuid = &bench::dial.u, .access_cb = access, .arg = nullptr, .descriptors = nullptr,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE, .min_key_size = 0,
     .val_handle = nullptr, .cpfd = nullptr},
    {}
};
constexpr ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &bench::dial_service.u, .includes = nullptr,
     .characteristics = dial},
    {}
};

void advertise(ble_npl_event*);

void leave() {
    link.close([](Peer peer) {
        disconnect(peer);
        std::printf("LIGHT BLE left session=%u\n", peer.session);
    });
}

int gap(ble_gap_event* event, void*) {
    if (event->type == BLE_GAP_EVENT_CONNECT && !event->connect.status) {
        const auto handle = event->connect.conn_handle;
        if (link.matches(handle)) {
            return 0;
        }
        if (!link.open(handle, [](Peer p) { return connect(p); })) {
            ble_gap_terminate(handle, BLE_ERR_REM_USER_CONN_TERM);
            return 0;
        }
        std::printf("LIGHT BLE connected session=%u\n", link.peer().session);
    } else if (event->type == BLE_GAP_EVENT_DISCONNECT) {
        if (link.matches(event->disconnect.conn.conn_handle)) {
            leave();
        }
        advertise(nullptr);
    } else if (event->type == BLE_GAP_EVENT_CONNECT || event->type == BLE_GAP_EVENT_ADV_COMPLETE) {
        advertise(nullptr);
    }
    return 0;
}

void advertise(ble_npl_event*) {
    if (link.active() || !ble_hs_synced() || ble_gap_adv_active()) {
        return;
    }
    ble_hs_adv_fields fields{};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &bench::dial_service;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    fields.name = reinterpret_cast<const std::uint8_t*>(name);
    fields.name_len = 8;
    fields.name_is_complete = 1;
    ble_gap_adv_params params{};
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    params.itvl_min = 80;
    params.itvl_max = 96;
    std::uint8_t address_type{};
    int result = ble_hs_util_ensure_addr(0);
    if (!result) {
        result = ble_hs_id_infer_auto(0, &address_type);
    }
    if (!result) {
        result = ble_gap_adv_set_fields(&fields);
    }
    if (!result) {
        result = ble_gap_adv_start(address_type, nullptr, BLE_HS_FOREVER, &params, gap, nullptr);
    }
    if (result) {
        std::printf("LIGHT advertise status=%d\n", result);
        require_setup("retry_timer", ble_npl_callout_reset(&retry, ble_npl_time_ms_to_ticks32(250)));
    }
}

void sync() {
    std::puts("LIGHT BLE sync");
    advertise(nullptr);
}
}  // namespace

void start_ble(const char* identity) {
    name = identity;
    ESP_ERROR_CHECK(nimble_port_init());
    ble_svc_gap_init();
    ble_svc_gatt_init();
    require_setup("name", ble_svc_gap_device_name_set(name));
    require_setup("count", ble_gatts_count_cfg(services));
    require_setup("add", ble_gatts_add_svcs(services));
    require_setup("advertise_callout", ble_npl_callout_init(&retry, nimble_port_get_dflt_eventq(), advertise, nullptr));
#if CONFIG_LIGHT_EXPERIMENT
    require_setup("reset_callout", ble_npl_callout_init(&reset_host, nimble_port_get_dflt_eventq(), trigger_reset, nullptr));
#endif
    ble_hs_cfg.sync_cb = sync;
    ble_hs_cfg.reset_cb = [](int reason) {
        leave();
        std::printf("LIGHT BLE reset reason=%d\n", reason);
    };
    nimble_port_freertos_init([](void*) { nimble_port_run(); });
}
}  // namespace light
