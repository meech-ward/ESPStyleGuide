#include "ble_latest.hpp"
#include "../../../AirBle/main/bench.hpp"

#include <esp_err.h>
#include <esp_timer.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>

#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string_view>

namespace {
constexpr std::uint32_t boot = 0x00abc123;
constexpr std::uint16_t attribute = 12;
std::int64_t time_ms = 1000;
const ble_gatt_chr_def* characteristic;
Gap gap;
unsigned advertisements{}, sent{};
std::uint16_t link{};
bool no_memory{}, reject{}, allocated{};
os_mbuf last_sent{};

void connect(std::uint16_t handle) {
    link = handle;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_CONNECT;
    event.connect.conn_handle = handle;
    assert(gap(&event, nullptr) == 0);
}

void subscribe(std::uint16_t handle, bool enabled) {
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_SUBSCRIBE;
    event.subscribe = {handle, attribute, enabled};
    assert(gap(&event, nullptr) == 0);
}

void disconnect(std::uint16_t handle) {
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISCONNECT;
    event.disconnect.conn.conn_handle = handle;
    event.disconnect.reason = 19;
    assert(gap(&event, nullptr) == 0);
}

os_mbuf read() {
    os_mbuf buffer{};
    ble_gatt_access_ctxt context{BLE_GATT_ACCESS_OP_READ_CHR, &buffer};
    const auto access = characteristic->access_cb;
    assert(access(77, attribute, &context, nullptr) == BLE_ATT_ERR_UNLIKELY);
    assert(access(link, attribute, &context, nullptr) == 0);
    return buffer;
}

void expect(const os_mbuf& bytes, unsigned sequence, unsigned age, int error = 0) {
    const auto result = bench::decode(bytes);
    assert(result && result->error == error && result->age_ms == age);
    if (sequence == 0) {
        assert(!result->sample);
    } else {
        const air::Sample expected{boot, sequence, sequence + 500, -2'500, 42'000};
        assert(result->sample == expected);
    }
}

void offer(unsigned sequence, std::uint64_t sampled, int error = 0) {
    ble_latest::update(history::Sample{{sampled, sequence + 500, -2'500, 42'000}, sequence}, error);
}

// A timeout runs the producer while the host is waiting and returns no event.
// Ordinary steps run inside the dispatched event. Every check after a step
// observes the real adapter's handling of that event and its pending value.
struct Step {
    ble_npl_event event;
    bool timeout = false;
};

Step steps[]{
    {{[] { ble_hs_cfg.sync_cb(); }}},
    {{[] { time_ms = 1249; }}, true},
    {{[] { assert(advertisements == 1); time_ms = 1250; }}, true},
    {{[] {
        assert(advertisements == 2);
        connect(1);
        expect(read(), 0, 0);
        subscribe(1, true);
    }}},
    {{[] { ble_latest::update({}, ESP_ERR_INVALID_RESPONSE); }}, true},
    {{[] {
        assert(sent == 1);
        expect(last_sent, 0, 0, ESP_ERR_INVALID_RESPONSE);
        time_ms = 1500;
        offer(1, 1280);
        offer(2, 1300);
        offer(2, 1300, ESP_ERR_TIMEOUT);
        expect(read(), 2, 200, ESP_ERR_TIMEOUT);
        assert(sent == 1);
    }}},
    {{[] {
        assert(sent == 2);
        expect(last_sent, 2, 200, ESP_ERR_TIMEOUT);
        disconnect(1);
        time_ms = 1600;
        offer(3, 1600);
    }}},
    {{[] {
        assert(sent == 2 && advertisements == 3);
        time_ms = 1700;
        connect(2);
        subscribe(2, true);
        subscribe(1, false);
        disconnect(1);
        expect(read(), 3, 100);
        no_memory = true;
        offer(4, 1700);
    }}},
    {{[] {
        assert(!no_memory && sent == 2);
        time_ms += 49;
    }}},
    {{[] { assert(sent == 2); ++time_ms; }}, true},
    {{[] {
        assert(sent == 3);
        expect(last_sent, 4, 50);
        reject = true;
        offer(4, 1700, ESP_ERR_TIMEOUT);
    }}},
    {{[] { assert(!reject && !allocated && sent == 3); time_ms += 50; }}, true},
    {{[] {
        // No read or new reading was needed to receive the final error.
        assert(sent == 4);
        expect(last_sent, 4, 100, ESP_ERR_TIMEOUT);
        reject = true;
        offer(5, 1800);
    }}},
    {{[] {
        assert(!reject && sent == 4);
        expect(read(), 5, 0);
        time_ms += 10;
        offer(6, 1810);
    }}},
    {{[] { assert(sent == 5); time_ms += 100; }}, true},
    {{[] {
        // The old retry must not fire after the replacement succeeds.
        assert(sent == 5);
        expect(last_sent, 6, 0);
        offer(7, 1910);
        reject = true;
    }}},
    {{[] { assert(!reject); reject = true; time_ms += 50; }}, true},
    {{[] { assert(!reject); reject = true; time_ms += 100; }}, true},
    {{[] { assert(!reject); reject = true; time_ms += 200; }}, true},
    {{[] { assert(!reject); time_ms = 80'000; }}, true},
    {{[] {
        assert(sent == 5 && !allocated);
        expect(read(), 7, UINT16_MAX);
        offer(8, 80'000);
        no_memory = true;
    }}},
    {{[] { assert(!no_memory); subscribe(2, false); }}},
    {{[] { time_ms += 50; subscribe(2, true); }}},
    {{[] {
        assert(sent == 5);
        offer(9, 80'050);
        reject = true;
    }}},
    {{[] { assert(!reject); disconnect(2); }}},
    {{[] { connect(3); subscribe(3, true); time_ms += 500; }}},
    {{[] {
        assert(sent == 5);
        expect(read(), 9, 500);
        offer(10, 80'550);
        time_ms += 50;
    }}, true},
    {{[] {
        assert(sent == 6 && !allocated);
        expect(last_sent, 10, 50);
        disconnect(3);
        assert(advertisements == 5);
        std::puts("BLE latest host simulation passed");
        std::exit(EXIT_SUCCESS);
    }}}
};
}  // namespace

std::int64_t esp_timer_get_time() { return time_ms * 1000; }

int ble_gatts_add_svcs(const ble_gatt_svc_def* services) {
    assert(services->uuid == &bench::service.u);
    characteristic = services->characteristics;
    assert(characteristic->uuid == &bench::reading.u);
    assert(characteristic->flags == (BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY));
    *characteristic->val_handle = attribute;
    return 0;
}

int ble_gap_adv_set_fields(const ble_hs_adv_fields* fields) {
    assert(fields->uuids128_is_complete && fields->num_uuids128 == 1);
    assert(fields->uuids128 == &bench::service && fields->name_is_complete);
    const std::string_view name{reinterpret_cast<const char*>(fields->name), fields->name_len};
    assert(name == "00abc123");
    return 0;
}

int ble_gap_adv_start(std::uint8_t, void*, int, const ble_gap_adv_params*, Gap callback, void*) {
    gap = callback;
    return ++advertisements == 1 ? BLE_HS_ENOMEM : 0;
}

int os_mbuf_append(os_mbuf* output, const void* input, std::size_t size) {
    assert(size == output->size());
    std::memcpy(output->data(), input, size);
    return 0;
}

os_mbuf* ble_hs_mbuf_from_flat(const void* input, std::size_t size) {
    static os_mbuf buffer;
    assert(!allocated);
    if (no_memory) {
        no_memory = false;
        return nullptr;
    }
    allocated = true;
    os_mbuf_append(&buffer, input, size);
    return &buffer;
}

int ble_gatts_notify_custom(std::uint16_t connection, std::uint16_t value, os_mbuf* packet) {
    assert(allocated && connection == link && value == attribute);
    allocated = false;
    if (reject) {
        reject = false;
        return 1;
    }
    last_sent = *packet;
    ++sent;
    return 0;
}

ble_npl_event* ble_npl_eventq_get(ble_npl_eventq* queue, TickType_t wait) {
    assert(queue == nimble_port_get_dflt_eventq() && wait == pdMS_TO_TICKS(50));
    static unsigned next{};
    assert(next < std::size(steps));
    auto& step = steps[next++];
    if (step.timeout) {
        step.event.dispatch();
        return nullptr;
    }
    return &step.event;
}

void nimble_port_freertos_init(void (*run)(void*)) {
    run(nullptr);
    std::abort();
}

int main() {
    ble_latest::start(boot);
    return EXIT_FAILURE;
}
