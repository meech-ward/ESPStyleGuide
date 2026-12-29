#include "bench.hpp"
#include <freertos/queue.h>

#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>

namespace {
using bench::command;
constexpr std::uint16_t handle = 3, attribute = 7;
Gap gap{};
QueueHandle_t queue{};
bool connected{};
int level{}, rejection{}, delayed_reason{};
bench::Write last{};
// S scan, C connected, W write, R read, T termination request, D disconnected.
std::string path;

void down(int reason) {
    assert(connected);
    connected = false;
    path += 'D';
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISCONNECT;
    event.disconnect = {reason, {handle}};
    gap(&event, nullptr);
}

void cycle(bool delayed) {
    path.clear();
    command("CUT 1234abcd");
    assert(path == "SCWTD" && last == (bench::Write{1, 0, 0, 0, 175}));
    assert(!connected && !queue->used);

    // Script ATT results. The peripheral's lease policy has separate tests.
    path.clear();
    level = 88;
    command("LINK 1234abcd");
    command("READ 88");
    rejection = bench::busy;
    command("WRITE 1 0 131");
    command("READ 88");
    rejection = 0;
    command("WRITE 1 0 0");
    command("READ 0");
    rejection = bench::bad_sequence;
    command("WRITE 1 75 128");
    command("READ 0");
    rejection = 0;
    command("WRITE 2 75 0");
    command("READ 75");
    command("WRITE 77 73 0");  // ConnectedLight timing profile's reset trigger.
    assert(last == (bench::Write{77, 0, 0, 0, 173}));
    assert(path == "SCRWRWRWRWRW" && !queue->used);
    if (delayed) {
        delayed_reason = 531;  // Deliver only when the caller starts waiting.
    } else {
        down(520);
        assert(queue->used == 1);
    }
    command("GONE");
    assert(path == "SCRWRWRWRWRWD" && !connected && !queue->used && !delayed_reason);

    // Reuse the same handle and attribute. A queued event would poison LINK.
    path.clear();
    level = 0;
    command("LINK 1234abcd");
    command("WRITE 4294967296 0 0");
    command("WRITE 1 156 0");
    command("WRITE 1 0 256");
    command("CUT 1234abcd");
    assert(path == "SC");
    command("WRITE 1 25 0");
    command("READ 25");
    command("WRITE 2 0 0");
    command("READ 0");
    command("LEAVE");
    assert(path == "SCWRWRTD" && !connected && !queue->used);
}
}  // namespace

int main() {
    bench::initialize_role();
    bench::start_role(0);
    for (int i = 0; i < 1000; ++i) {
        cycle(i % 2);
    }
}

void bench::report(const char*, const char*) {}

int xQueueReceive(QueueHandle_t q, void* out, TickType_t ticks) {
    queue = q;
    if (!q->used && delayed_reason) {
        assert(ticks == pdMS_TO_TICKS(5000));
        down(std::exchange(delayed_reason, 0));
    }
    assert(q->used);
    std::memcpy(out, q->slots[q->head].data(), q->width);
    q->head = (q->head + 1) % q->slots.size();
    --q->used;
    return pdPASS;
}

int ble_hs_adv_parse_fields(ble_hs_adv_fields* fields, const std::uint8_t* name, unsigned length) {
    *fields = {&bench::dial_service, 1, name, length, 1};
    return 0;
}
int ble_gap_disc(std::uint8_t, int, const ble_gap_disc_params*, Gap callback, void*) {
    path += 'S';
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_DISC;
    event.disc = {BLE_HCI_ADV_RPT_EVTYPE_ADV_IND, reinterpret_cast<const std::uint8_t*>("1234abcd"), 8, {23}};
    return callback(&event, nullptr);
}
int ble_gap_disc_cancel() { return 0; }

int ble_gap_connect(std::uint8_t, const ble_addr_t*, int, const ble_gap_conn_params*, Gap callback, void*) {
    assert(!connected);
    gap = callback;
    connected = true;
    path += 'C';
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_CONNECT;
    event.connect = {0, handle};
    return gap(&event, nullptr);
}
int ble_gap_terminate(std::uint16_t h, int reason) {
    assert(h == handle && reason == BLE_ERR_REM_USER_CONN_TERM);
    path += 'T';
    down(534);
    return 0;
}

int ble_gattc_disc_svc_by_uuid(std::uint16_t, const ble_uuid_t*, Service found, void*) {
    ble_gatt_error ok{}, end{BLE_HS_EDONE};
    ble_gatt_svc service{5, 10};
    found(handle, &ok, &service, nullptr);
    return found(handle, &end, nullptr, nullptr);
}
int ble_gattc_disc_chrs_by_uuid(std::uint16_t, std::uint16_t, std::uint16_t, const ble_uuid_t*,
                               Characteristic found, void*) {
    ble_gatt_error ok{}, end{BLE_HS_EDONE};
    ble_gatt_chr dial{1, attribute};
    found(handle, &ok, &dial, nullptr);
    return found(handle, &end, nullptr, nullptr);
}
int ble_gattc_read(std::uint16_t h, std::uint16_t a, Result read, void*) {
    assert(connected && h == handle && a == attribute);
    path += 'R';
    ble_gatt_error ok{};
    bench::Status state{static_cast<std::uint8_t>(100 + level), level != 0};
    ble_gatt_attr attr{&state};
    return read(h, &ok, &attr, nullptr);
}
int ble_gattc_write_flat(std::uint16_t h, std::uint16_t a, const void* data, unsigned length, Result write, void*) {
    assert(connected && h == handle && a == attribute && length == last.size());
    path += 'W';
    std::memcpy(last.data(), data, length);
    if (!rejection) {
        level = bench::decode(last).percent;
    }
    ble_gatt_error result{BLE_HS_ATT_ERR(rejection)};
    return write(h, &result, nullptr, nullptr);
}
