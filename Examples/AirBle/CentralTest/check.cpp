#include "bench.hpp"

#include <esp_timer.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <host/util/util.h>

#include <cassert>
#include <cstdio>
#include <cstdlib>

namespace {
using bench::command;
constexpr std::uint16_t connection = 7, attribute = 23;
constexpr char name[] = "0123abcd";
constexpr auto watch = "WATCH 0123abcd";

std::int64_t time_ms{};
Gap callback{};
void* cookie{};
void* cancelled{};
Result read_back{};
unsigned scans{}, cancels{}, terminations{}, requests{}, address_checks{};
bool scanning{}, connecting{}, connected{}, scan_busy{}, lose_link{}, synced = true;

void peer(const char* id = name) {
    assert(scanning);
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISC;
    event.disc = {BLE_HCI_ADV_RPT_EVTYPE_ADV_IND, reinterpret_cast<const std::uint8_t*>(id), 8, {17}};
    callback(&event, cookie);
}

void link(int status = 0) {
    connecting = false;
    connected = !status;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_CONNECT;
    event.connect = {status, connection};
    callback(&event, cookie);
}

void down(int reason = 534) {
    assert(connected);
    connected = false;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISCONNECT;
    event.disconnect = {reason, {connection}};
    callback(&event, cookie);
}

os_mbuf sample(unsigned seq, unsigned age = 0, int error = 0) {
    if (!seq) {
        return {};
    }
    return bench::encode({air::Sample{1, seq, 500 + seq, 25'000, 40'000}, age, error});
}

void notify(unsigned seq, int error = 0) {
    auto bytes = sample(seq, 0, error);
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_NOTIFY_RX;
    event.notify_rx = {attribute, &bytes};
    callback(&event, cookie);
}

void reply(os_mbuf bytes) {
    assert(read_back);
    ble_gatt_attr attr{&bytes};
    ble_gatt_error ok{};
    read_back(connection, &ok, &attr, cookie);
    read_back = nullptr;
}

// Each step runs only when the real worker has drained all queued events.
// A step can supply several events or advance the clock without an event.
using Step = void (*)(TickType_t wait);
constexpr Step steps[]{
    [](TickType_t) { // The ninth advertisement crosses the control reserve.
        for (unsigned i = 0; i < 9; ++i) {
            peer("deadbeef");
        }
    },
    [](TickType_t) {
        assert(scanning && scans == 1);
        scan_busy = true;
        command("STOP");
    },
    [](TickType_t wait) {
        assert(wait != portMAX_DELAY && scanning);
        scan_busy = scanning = false;
        ble_gap_event event{};
        event.type = BLE_GAP_EVENT_DISC_COMPLETE;
        callback(&event, cookie);
    },
    [](TickType_t wait) {
        assert(wait == portMAX_DELAY);
        command(watch);
    },
    [](TickType_t) { peer(); },
    [](TickType_t) { // Stack removed pending procedure but has not inserted the link yet.
        assert(connecting);
        connecting = false;
        cancelled = cookie;
        command("STOP");
        command(watch);
    },
    [](TickType_t wait) {
        assert(wait != portMAX_DELAY && scans == 2 && !terminations);
        time_ms += 2600; // Even the close deadline is not a completed cancellation.
    },
    [](TickType_t wait) {
        assert(wait != portMAX_DELAY);
        link();
    },
    [](TickType_t wait) {
        assert(wait != portMAX_DELAY && terminations == 1);
        down();
    },
    [](TickType_t wait) {
        assert(wait == portMAX_DELAY);
        command(watch);
    },
    [](TickType_t) { peer(); },
    [](TickType_t) {
        assert(connecting);
        command("STOP");
    },
    [](TickType_t wait) {
        assert(wait != portMAX_DELAY && cancels == 1);
        link(BLE_HS_EAPP);
    },
    [](TickType_t wait) {
        assert(wait == portMAX_DELAY);
        command(watch);
    },
    [](TickType_t) { peer(); },
    [](TickType_t) { link(); },
    [](TickType_t) { // Old success with the reused numeric handle must have no effect.
        assert(requests == 1 && connected);
        ble_gap_event event{};
        event.type = BLE_GAP_EVENT_CONNECT;
        event.connect = {0, connection};
        callback(&event, cancelled);
        reply(sample(0));
    },
    [](TickType_t wait) {
        assert(terminations == 1 && wait == pdMS_TO_TICKS(30'000));
        time_ms += 30'000; // A first notification vanished while the client was WAITING.
    },
    [](TickType_t) {
        assert(requests == 2);
        reply(sample(1));
        for (unsigned seq = 2; seq <= 10; ++seq) {
            notify(seq);
        }
    },
    [](TickType_t) {
        assert(connected && requests == 2);
        time_ms += 1000;
    },
    [](TickType_t) {
        assert(requests == 3);
        notify(11);           // Response is older than the notification.
        reply(sample(10));
    },
    [](TickType_t) { time_ms += 12'000; },
    [](TickType_t) {
        assert(requests == 4);
        reply(sample(11, 12'000));
    },
    [](TickType_t wait) {
        assert(wait == pdMS_TO_TICKS(30'000));
        time_ms += 30'000;
    },
    [](TickType_t) {
        assert(requests == 5 && terminations == 1);
        reply(sample(11, 42'000, 263)); // Missed terminal sensor error.
    },
    [](TickType_t wait) {
        assert(wait == pdMS_TO_TICKS(30'000));
        time_ms += 30'000;
    },
    [](TickType_t) {
        assert(requests == 6);
        notify(11, 264);
        reply(sample(11, 65'535)); // An older response cannot clear the new fault.
    },
    [](TickType_t wait) {
        assert(wait == pdMS_TO_TICKS(30'000));
        time_ms += 30'000;
    },
    [](TickType_t) {
        assert(requests == 7);
        reply(sample(12));
    },
    [](TickType_t wait) {
        assert(wait == pdMS_TO_TICKS(100));
        connected = synced = false;
        ble_hs_cfg.reset_cb(17);
    },
    [](TickType_t) { time_ms += 250; },
    [](TickType_t) {
        assert(scans == 4 && !address_checks);
        synced = true;
        time_ms += 500;
    },
    [](TickType_t) {
        assert(scans == 5 && address_checks == 1);
        peer();
    },
    [](TickType_t) {
        lose_link = true; // Subscription succeeded, first read finds a dead connection.
        link();
    },
    [](TickType_t) {
        assert(!connected && !scanning);
        time_ms += 1000;
    },
    [](TickType_t) {
        assert(scans == 6);
        peer();
    },
    [](TickType_t) { // Lose the connect event in a full queue during STOP.
        command("STOP");
        for (int i = 0; i < 11; ++i) {
            command(watch);
        }
        link();
    },
    [](TickType_t) {
        assert(terminations == 2 && connected);
        down();
    },
    [](TickType_t wait) {
        assert(wait == portMAX_DELAY && !connected && !scanning && !connecting);
        command(watch);
    },
    [](TickType_t) { // Losing scan completion is different from losing an advertisement.
        assert(scanning);
        for (int i = 0; i < 12; ++i) {
            command(watch);
        }
        scanning = false;
        ble_gap_event event{};
        event.type = BLE_GAP_EVENT_DISC_COMPLETE;
        callback(&event, cookie);
    },
    [](TickType_t) { time_ms += 250; },
    [](TickType_t) {
        assert(scans == 8 && scanning);
        for (int i = 0; i < 12; ++i) {
            command(watch);
        }
        scanning = false;
        ble_hs_cfg.reset_cb(18); // Full queue must not lose the reset either.
    },
    [](TickType_t) { time_ms += 500; },
    [](TickType_t) {
        assert(scans == 9 && address_checks == 2 && scanning);
        command("STOP");
    },
    [](TickType_t wait) {
        assert(wait == portMAX_DELAY && !connected && !scanning && !connecting);
        std::puts("CENTRAL simulation passed");
        std::exit(EXIT_SUCCESS);
    },
};
}  // namespace

void bench::report(const char*, const char*) {}
std::int64_t esp_timer_get_time() { return time_ms * 1000; }

int xTaskCreate(void (*entry)(void*), const char*, unsigned, void*, unsigned, void*) {
    command(watch);
    entry(nullptr);
    std::abort();
}

int xQueueReceive(QueueHandle_t queue, void* value, TickType_t wait) {
    static unsigned step{};
    if (!queue->used) {
        assert(step < std::size(steps));
        steps[step++](wait);
    }
    if (!queue->used) {
        return 0;
    }
    std::memcpy(value, queue->slots[queue->head].data(), queue->width);
    queue->head = (queue->head + 1) % queue->slots.size();
    --queue->used;
    return pdPASS;
}

int ble_hs_synced() { return synced; }
int ble_hs_util_ensure_addr(int) { ++address_checks; return 0; }
int ble_hs_id_infer_auto(int, std::uint8_t* type) { *type = 1; return 0; }
int ble_hs_adv_parse_fields(ble_hs_adv_fields* out, const std::uint8_t* data, unsigned size) {
    *out = {&bench::service, 1, data, size, 1};
    return 0;
}
int ble_gap_disc(std::uint8_t type, int, const ble_gap_disc_params* p, Gap gap, void* token) {
    assert(!connected && !connecting && !scanning && p->filter_duplicates);
    assert(type == (address_checks ? 1 : 0));
    ++scans;
    scanning = true;
    callback = gap;
    cookie = token;
    return 0;
}
int ble_gap_disc_active() { return scanning; }
int ble_gap_disc_cancel() {
    if (scan_busy) {
        return BLE_HS_EAPP;
    }
    scanning = false;
    return 0;
}
int ble_gap_connect(std::uint8_t, const ble_addr_t* peer_addr, int, const ble_gap_conn_params*,
                    Gap gap, void* token) {
    assert(!scanning && !connected && !connecting && peer_addr->id == 17);
    connecting = true;
    callback = gap;
    cookie = token;
    return 0;
}
int ble_gap_conn_active() { return connecting; }
int ble_gap_conn_cancel() { assert(connecting); ++cancels; return 0; }
int ble_gap_conn_find_by_addr(const ble_addr_t* peer_addr, ble_gap_conn_desc* out) {
    if (!connected || peer_addr->id != 17) {
        return BLE_HS_ENOTCONN;
    }
    out->conn_handle = connection;
    return 0;
}
int ble_gap_conn_find(std::uint16_t handle, ble_gap_conn_desc*) {
    return connected && handle == connection ? 0 : BLE_HS_ENOTCONN;
}
int ble_gap_terminate(std::uint16_t handle, int) {
    assert(connected && handle == connection);
    ++terminations;
    return 0;
}

int ble_gattc_disc_svc_by_uuid(std::uint16_t handle, const ble_uuid_t*, Service service, void* token) {
    const ble_gatt_error ok{}, done{BLE_HS_EDONE};
    const ble_gatt_svc match{20, 24};
    service(handle, &ok, &match, token);
    service(handle, &done, nullptr, token);
    return 0;
}
int ble_gattc_disc_chrs_by_uuid(std::uint16_t handle, std::uint16_t, std::uint16_t, const ble_uuid_t*,
                               Characteristic chr, void* token) {
    const ble_gatt_error ok{}, done{BLE_HS_EDONE};
    const ble_gatt_chr match{BLE_GATT_CHR_PROP_READ | BLE_GATT_CHR_PROP_NOTIFY, attribute};
    chr(handle, &ok, &match, token);
    chr(handle, &done, nullptr, token);
    return 0;
}
int ble_gattc_disc_all_dscs(std::uint16_t handle, std::uint16_t, std::uint16_t, Descriptor dsc, void* token) {
    const ble_gatt_error ok{}, done{BLE_HS_EDONE};
    const ble_gatt_dsc match{{}, 24};
    dsc(handle, &ok, attribute, &match, token);
    dsc(handle, &done, attribute, nullptr, token);
    return 0;
}
int ble_gattc_write_flat(std::uint16_t handle, std::uint16_t, const void*, unsigned, Result ack, void* token) {
    const ble_gatt_error ok{};
    ack(handle, &ok, nullptr, token);
    return 0;
}
int ble_gattc_read(std::uint16_t, std::uint16_t value, Result read, void*) {
    assert(value == attribute && !read_back);
    if (lose_link) {
        down(520);
        return BLE_HS_ENOTCONN;
    }
    read_back = read;
    ++requests;
    return 0;
}

int main() {
    bench::initialize_role();
    bench::start_role(0);
    return EXIT_FAILURE;
}
