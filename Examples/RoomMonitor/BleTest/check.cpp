#include "ble_wire.hpp"
#include "central.hpp"
#include "protocol.hpp"

#include <esp_timer.h>
#include <freertos/queue.h>

#include <cassert>
#include <cstring>
#include <latch>
#include <thread>
#include <utility>

#ifdef NDEBUG
#error "These executable checks require assertions."
#endif

namespace {
namespace wire = room::ble;
constexpr std::uint64_t boot = 0x1122334455667788;
constexpr std::uint16_t handle = 2, attribute = 9;
constexpr std::string_view name = "RoomAir";
constexpr wire::Edit example{0x88, 0x77, 0x66, 0x55, 0x44, 0x33, 0x22, 0x11,
                             1, 0, 0, 0, 0xb0, 0x04};
static_assert(wire::edit({boot, 1}, 1200) == example);

struct Request {
    wire::Edit bytes{};
    std::size_t length{14};
    bool broken{};
};

unsigned OS_MBUF_PKTLEN(const Request* packet) { return packet->length; }

int os_mbuf_copydata(const Request* packet, int start, std::size_t length, void* bytes) {
    assert(!start && length == packet->bytes.size() && length == packet->length);
    std::memcpy(bytes, packet->bytes.data(), length);
    return packet->broken;
}

struct Memory : room::Store {
    unsigned writes{};
    room::Lookup initial{};
    room::Save next{};
    bool pause{};
    std::latch started{1}, finish{1};

    room::Lookup restore() override { return initial; }
    room::Save write(std::uint16_t) override {
        ++writes;
        if (pause) {
            started.count_down();
            finish.wait();
        }
        return std::exchange(next, {});
    }
};

Memory store;
room::Service monitor{boot, store};
Gap gap{};
void* cookie{};
bool connected{}, scanning{}, other{}, absent{}, malformed{}, lose_reply{};
unsigned scans{}, writes{};
int reply{};

void down(void* id) {
    ble_gap_event lost{};
    lost.type = BLE_GAP_EVENT_DISCONNECT;
    lost.disconnect = {520, {handle}};
    if (id == cookie) {
        assert(connected);
        connected = false;
    }
    gap(&lost, id);
}

void packet_checks() {
    Memory broken;
    broken.initial = std::unexpected(55);
    room::Service missing{boot, broken};
    const auto unavailable = wire::status(missing.snapshot(), 0);
    assert(unavailable[12] == 0xff && unavailable[13] == 0xff && unavailable[16] == 20);
    Memory memory;
    room::Service service{boot, memory};
    const wire::Status initial{0x88, 0x77, 0x66, 0x55, 0x44, 0x33, 0x22, 0x11,
                               1, 0, 0, 0, 0xe8, 0x03, 0, 0, 8, 0, 0, 1};
    assert(wire::status(service.snapshot(), 5000) == initial);
    Request packet{example};
    packet.length = 13;
    assert(wire::write(service, &packet) == 13);
    packet.length = 15;
    assert(wire::write(service, &packet) == 13);
    packet = {example, 14, true};
    assert(wire::write(service, &packet) == 13);
    packet = {wire::edit({boot - 1, 1}, 1200)};
    assert(wire::write(service, &packet) == 0x81 && !memory.writes);

    memory.pause = true;
    std::thread writer{[&] {
        assert(room::command(service, "SET 1122334455667788 1 1200") == room::Outcome::saved);
    }};
    memory.started.wait();
    packet = {example};
    assert(wire::write(service, &packet) == 0x82);
    assert(service.record(5000, 1250, 20000, 50000).reading->sequence == 1);
    assert(wire::status(service.snapshot(), 5000)[17] == 3);
    memory.finish.count_down();
    writer.join();
    assert(memory.writes == 1 && wire::status(service.snapshot(), 5000)[17] == 5);
    assert(wire::status(service.snapshot(), 16'999)[17] == 5);
    assert(wire::status(service.snapshot(), 17'000)[17] == 6);
    service.fault(264);
    const wire::Status failed{0x88, 0x77, 0x66, 0x55, 0x44, 0x33, 0x22, 0x11,
                              2, 0, 0, 0, 0xb0, 0x04, 0xe2, 0x04, 3, 0, 1, 1};
    assert(wire::status(service.snapshot(), 5000) == failed);
}
}  // namespace

int main() {
    packet_checks();
    using peer::command;
    peer::initialize();
    peer::start(0);
    assert(!command("READ") && command("ID"));
    absent = true;
    assert(!command("CONNECT") && scans == 1);
    for (int ms : {500, 1000, 2000, 4000, 8000, 8000}) {
        const auto attempts = scans;
        now_us += ms * 1000 - 1;
        peer::tick();
        assert(scans == attempts);
        ++now_us;
        peer::tick();
        assert(!connected && scans == attempts + 1);
    }
    absent = false;
    now_us += 8000000;
    peer::tick();
    assert(connected && scans == 8 && command("ID"));
    assert(!command("SET 1200") && !writes);
    assert(command("READ") && !command("SET 65536") && !command("SET 0x10") && !writes);
    assert(!command("SET 399") && reply == 0x80 && !store.writes);
    assert(!command("SET 1000") && writes == 1);
    assert(command("READ") && command("SET 0") && monitor.snapshot().limit == 0);
    assert(command("READ"));
    assert(room::command(monitor, "SET 1122334455667788 2 1200") == room::Outcome::saved);
    assert(!command("SET 1100") && reply == 0x81 && store.writes == 2);
    store.next = std::unexpected(room::SaveFailure{42, false});
    assert(command("READ") && !command("SET 1250") && reply == 0x83);
    assert(monitor.snapshot().revision == 3 && !monitor.snapshot().uncertain);
    store.next = std::unexpected(room::SaveFailure{43, true});
    assert(command("READ") && !command("SET 1300") && reply == 0x84);
    assert(monitor.snapshot().revision == 4 && monitor.snapshot().uncertain);

    // The device accepted the edit but the reply never arrived.
    auto* old = cookie;
    lose_reply = true;
    assert(command("READ") && !command("SET 1400") && !connected);
    assert(monitor.snapshot().limit == 1400 && store.writes == 5);
    char report[768];
    const auto json = room::json(report, monitor.snapshot(), 5000, room::Outcome::none, {});
    assert(json && json->contains(R"("revision":5,"limit":1400)") && json->contains(R"("uncertain":false)"));
    now_us += 500000;
    peer::tick();
    assert(connected && cookie != old && !command("SET 1400") && store.writes == 5);
    assert(command("READ"));
    down(old);  // Late disconnect with the same handle from a previous session.
    assert(command("SET 1500") && store.writes == 6);
    assert(command("READ"));
    down(cookie);
    assert(!command("SET 1200") && command("CONNECT") && !command("SET 1200"));
    malformed = true;
    assert(!command("READ") && !connected && command("DISCONNECT"));
    const auto count = scans;
    now_us += 10000000;
    peer::tick();
    assert(count == scans && !connected && store.writes == 6);
}

void peer::identify(const char* target, bool linked) {
    assert(target == name && linked == connected);
}

int xQueueReceive(QueueHandle_t queue, void* out, TickType_t) {
    if (!queue->used) {
        return 0;
    }
    std::memcpy(out, queue->slots[queue->head].data(), queue->width);
    queue->head = (queue->head + 1) % queue->slots.size();
    --queue->used;
    return pdPASS;
}

int ble_hs_adv_parse_fields(ble_hs_adv_fields* fields, const std::uint8_t* bytes, unsigned length) {
    static constexpr ble_uuid128_t unrelated{};
    *fields = {other ? &unrelated : &wire::service_id, 1, bytes, length, 1};
    return 0;
}

int ble_gap_disc(std::uint8_t, int ms, const ble_gap_disc_params* scan, Gap callback, void* arg) {
    assert(!connected && !scanning && scan->passive && ms == 4000);
    ++scans;
    ble_gap_event event{};
    if (absent) {
        event.type = BLE_GAP_EVENT_DISC_COMPLETE;
        return callback(&event, arg);
    }
    scanning = true;
    event.type = BLE_GAP_EVENT_DISC;
    event.disc = {BLE_HCI_ADV_RPT_EVTYPE_ADV_IND,
                  reinterpret_cast<const std::uint8_t*>(name.data()), unsigned(name.size()), {23}};
    other = true;
    callback(&event, arg);
    assert(scanning);
    other = false;
    --event.disc.length_data;
    callback(&event, arg);
    assert(scanning);
    ++event.disc.length_data;
    return callback(&event, arg);
}

int ble_gap_disc_cancel() {
    assert(scanning);
    scanning = false;
    return 0;
}

int ble_gap_connect(std::uint8_t, const ble_addr_t* address, int ms,
                    const ble_gap_conn_params*, Gap callback, void* arg) {
    assert(!connected && !scanning && address->id == 23 && ms == 5000);
    gap = callback;
    cookie = arg;
    connected = true;
    ble_gap_event event{};
    event.type = BLE_GAP_EVENT_CONNECT;
    event.connect = {0, handle};
    return gap(&event, arg);
}

int ble_gap_terminate(std::uint16_t h, int reason) {
    assert(h == handle && reason == BLE_ERR_REM_USER_CONN_TERM);
    down(cookie);
    return 0;
}

int ble_gattc_disc_svc_by_uuid(std::uint16_t h, const ble_uuid_t* uuid, Service found, void* arg) {
    assert(h == handle && !ble_uuid_cmp(uuid, &wire::service_id.u));
    ble_gatt_error ok{}, end{BLE_HS_EDONE};
    ble_gatt_svc svc{5, 10};
    found(handle, &ok, &svc, arg);
    return found(handle, &end, nullptr, arg);
}

int ble_gattc_disc_chrs_by_uuid(std::uint16_t h, std::uint16_t first, std::uint16_t last,
                               const ble_uuid_t* uuid, Characteristic found, void* arg) {
    assert(h == handle && first == 5 && last == 10 && !ble_uuid_cmp(uuid, &wire::setting_id.u));
    ble_gatt_error ok{}, end{BLE_HS_EDONE};
    ble_gatt_chr chr{BLE_GATT_CHR_PROP_READ | BLE_GATT_CHR_PROP_WRITE, attribute};
    found(handle, &ok, &chr, arg);
    return found(handle, &end, nullptr, arg);
}

int ble_gattc_read(std::uint16_t h, std::uint16_t a, Result read, void* arg) {
    assert(connected && h == handle && a == attribute);
    os_mbuf data = wire::status(monitor.snapshot(), now_us / 1000);
    if (malformed) {
        data[19] = 2;
    }
    ble_gatt_attr attr{&data};
    ble_gatt_error ok{};
    return read(h, &ok, &attr, arg);
}

int ble_gattc_write_flat(std::uint16_t h, std::uint16_t a, const void* data, unsigned length,
                         Result write, void* arg) {
    Request packet;
    assert(connected && h == handle && a == attribute && length == packet.bytes.size());
    ++writes;
    std::memcpy(packet.bytes.data(), data, length);
    reply = wire::write(monitor, &packet);
    if (std::exchange(lose_reply, false)) {
        down(cookie);
        return 0;
    }
    ble_gatt_error result{BLE_HS_ATT_ERR(reply)};
    return write(h, &result, nullptr, arg);
}
