#include "ble.hpp"
#include "ble_wire.hpp"
#include "service.hpp"

#include <esp_timer.h>

#include <algorithm>
#include <cassert>
#include <cstring>
#include <string_view>
#include <utility>

#ifdef NDEBUG
#error "These executable checks require assertions."
#endif

namespace {
namespace wire = room::ble;
std::string_view trial;
constexpr std::uint64_t boot = 73;
const ble_gatt_chr_def* setting{};
Gap gap{};
ble_npl_callout* timer{};
bool synced{}, advertising{}, pending{}, refuse_ad{}, no_space{};
unsigned starts{}, length{};

struct Memory : room::Store {
    unsigned writes{};
    room::Lookup restore() override { return std::unexpected(42); }
    room::Save write(std::uint16_t ppm) override {
        assert(ppm == 1200);
        ++writes;
        return {};
    }
};

void connect(std::uint16_t handle, int status = 0) {
    assert(advertising);
    advertising = false;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_CONNECT;
    event.connect = {status, handle};
    assert(!gap(&event, nullptr));
}

void disconnect(std::uint16_t handle) {
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISCONNECT;
    event.disconnect = {{handle}, 19};
    assert(!gap(&event, nullptr));
}

void fire() {
    assert(std::exchange(pending, false));
    ble_npl_event event{};
    timer->fire(&event);
}

int access(std::uint16_t handle, int op, os_mbuf& buffer) {
    ble_gatt_access_ctxt ctx{op, &buffer};
    return setting->access_cb(handle, 5, &ctx, setting->arg);
}

os_mbuf read(std::uint16_t handle, int expected = 0) {
    os_mbuf data{};
    assert(access(handle, BLE_GATT_ACCESS_OP_READ_CHR, data) == expected);
    return data;
}

int write(std::uint16_t handle, unsigned size = 14) {
    const auto edit = wire::edit({boot, 1}, 1200);
    os_mbuf data{};
    std::copy(edit.begin(), edit.end(), data.begin());
    length = size;
    return access(handle, BLE_GATT_ACCESS_OP_WRITE_CHR, data);
}
}  // namespace

int main(int argc, char** argv) {
    assert(argc == 2);
    trial = argv[1];
    Memory store;
    room::Service monitor{boot, store};
    const int result = room::start_ble(monitor);
    if (trial == "host" || trial == "timer") {
        assert(result == (trial == "host" ? ESP_ERR_NO_MEM : ESP_FAIL));
        assert(!starts && room::start_ble(monitor) == ESP_ERR_INVALID_STATE);
        return 0;
    }
    assert(result == ESP_OK && !starts && ble_hs_cfg.sync_cb && ble_hs_cfg.reset_cb);
    synced = true;
    refuse_ad = true;
    ble_hs_cfg.sync_cb();
    assert(!advertising && pending);
    fire();
    assert(advertising && starts == 2);
    ble_hs_cfg.sync_cb();
    assert(starts == 2);
    connect(0, 1);
    assert(advertising && starts == 3);
    connect(0);
    disconnect(17);
    assert(!advertising && !pending);

    // A second start must leave the first service installed.
    room::Service other{boot + 1, store};
    assert(room::start_ble(other) == ESP_ERR_INVALID_STATE);
    const auto unknown = read(0);
    assert(unknown[0] == boot && unknown[12] == 255 && unknown[13] == 255);
    assert(unknown[16] == 20 && unknown[17] == 0 && unknown[19] == 1);
    no_space = true;
    read(0, BLE_ATT_ERR_INSUFFICIENT_RES);
    read(17, BLE_ATT_ERR_UNLIKELY);
    assert(write(17) == BLE_ATT_ERR_UNLIKELY && write(0, 13) == 13 && !store.writes);

    now_us = 5'000'000;
    (void)monitor.record(5000, 1250, 21000, 51000);
    assert(!write(0) && store.writes == 1);
    const auto saved = read(0);
    assert(saved[8] == 2 && saved[16] == 1 && saved[17] == 5 && saved[18] == 1);
    assert(write(0) == 0x81 && store.writes == 1);
    now_us = 10'000'000;
    (void)monitor.record(10000, 1250, 21000, 51000);
    now_us = 21'999'999;
    assert(read(0)[17] == 3);
    ++now_us;
    assert(read(0)[17] == 6);
    monitor.fault(264);
    const auto fault = read(0);
    assert(fault[14] == 0xe2 && fault[15] == 4 && fault[16] == 3 && fault[17] == 0);

    synced = false;
    ble_hs_cfg.reset_cb(8);
    read(0, BLE_ATT_ERR_UNLIKELY);
    read(BLE_HS_CONN_HANDLE_NONE, BLE_ATT_ERR_UNLIKELY);
    assert(!advertising && !pending);
    synced = true;
    ble_hs_cfg.sync_cb();
    connect(2);
    refuse_ad = true;
    disconnect(2);
    assert(!advertising && pending);
    read(2, BLE_ATT_ERR_UNLIKELY);
    synced = false;
    ble_hs_cfg.reset_cb(9);
    fire();  // A timer from before the reset cannot advertise until sync.
    assert(!advertising && !pending);
    synced = true;
    ble_hs_cfg.sync_cb();
    advertising = false;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_ADV_COMPLETE;
    assert(!gap(&event, nullptr) && advertising);
    connect(2);
    assert(read(2) == fault);
    disconnect(2);
    assert(advertising && !pending && store.writes == 1);
}

unsigned OS_MBUF_PKTLEN(const os_mbuf*) { return length; }
int os_mbuf_copydata(const os_mbuf* data, int offset, int n, void* out) {
    assert(offset == 0 && n == 14 && length == 14);
    std::memcpy(out, data->data(), n);
    return 0;
}
int os_mbuf_append(os_mbuf* out, const void* data, std::size_t n) {
    assert(n == out->size());
    if (std::exchange(no_space, false)) {
        return BLE_HS_ENOMEM;
    }
    std::memcpy(out->data(), data, n);
    return 0;
}

int ble_gatts_add_svcs(const ble_gatt_svc_def* defs) {
    assert(defs->type == BLE_GATT_SVC_TYPE_PRIMARY && defs->uuid == &wire::service_id.u);
    setting = defs->characteristics;
    assert(setting->uuid == &wire::setting_id.u && setting->access_cb);
    assert(setting->flags == (BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE));
    assert(!setting[1].uuid && !defs[1].uuid);
    return 0;
}

int esp_nimble_enable(void* host) {
    assert(host && setting && timer && ble_hs_cfg.sync_cb && ble_hs_cfg.reset_cb);
    return trial == "host" ? ESP_ERR_NO_MEM : ESP_OK;
}

int ble_hs_synced() { return synced; }
int ble_gap_adv_active() { return advertising; }
int ble_gap_adv_set_fields(const ble_hs_adv_fields* fields) {
    assert(synced && !advertising);
    assert(fields->num_uuids128 == 1 && fields->uuids128 == &wire::service_id);
    assert(fields->name_is_complete && fields->name_len == 7 && !std::memcmp(fields->name, "RoomAir", 7));
    return 0;
}
int ble_gap_adv_start(std::uint8_t, void*, int duration, const ble_gap_adv_params* params, Gap cb, void*) {
    assert(duration == BLE_HS_FOREVER && params->conn_mode == BLE_GAP_CONN_MODE_UND);
    ++starts;
    if (std::exchange(refuse_ad, false)) {
        return BLE_HS_ENOMEM;
    }
    advertising = true;
    gap = cb;
    return 0;
}

int ble_npl_callout_init(ble_npl_callout* callout, ble_npl_eventq* queue,
                         void (*fire)(ble_npl_event*), void*) {
    assert(queue == nimble_port_get_dflt_eventq() && fire);
    timer = callout;
    timer->fire = fire;
    return trial == "timer" ? BLE_HS_ENOMEM : 0;
}
int ble_npl_callout_reset(ble_npl_callout* callout, unsigned ticks) {
    assert(callout == timer && ticks == pdMS_TO_TICKS(500));
    pending = true;
    return 0;
}
