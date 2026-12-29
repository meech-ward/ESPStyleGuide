#include "bench.hpp"

#ifdef CONTROL_BENCH
#include "../../Wifi/main/commands.hpp"
#endif

#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <type_traits>

namespace bench {
namespace {
#if CONFIG_ESPTOOLPY_FLASHSIZE_8MB
constexpr auto profile = "sense";
#elif CONFIG_ESPTOOLPY_FLASHSIZE_16MB
constexpr auto profile = "plus";
#else
#error "Use the 8 MB Sense or the 16 MB Plus central profile."
#endif

// One client and one in-flight request. Callbacks post value copies only.
// On unexpected events we end the run and reboot the test peer before reuse.
enum class Event { connected, service_found, characteristic_found, read, written, disconnected };

struct Reply {
    Event event;
    int status;
    std::uint16_t first{};
    std::uint16_t last{};
    Status state{};
};
static_assert(std::is_trivially_copyable_v<Reply>);

QueueHandle_t replies;
std::uint8_t address_type{};
std::array<char, 8> target{};
std::uint16_t handle{};
std::uint16_t attribute{};

[[noreturn]] void fail(const char* stage, int code) {
    std::printf("FAIL stage=%s code=%d\nEND FAIL\n", stage, code);
    std::fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
}

void started(const char* stage, int code) {
    if (code) {
        fail(stage, code);
    }
}

void post(const Reply& reply) {
    // Discovery emits a match followed by completion. Never block NimBLE.
    if (xQueueSend(replies, &reply, 0) != pdPASS) {
        std::abort();
    }
}

Reply next(const char* stage, Event expected, int status = 0, int timeout_ms = 3000) {
    Reply reply{};
    if (xQueueReceive(replies, &reply, pdMS_TO_TICKS(timeout_ms)) != pdPASS) {
        fail(stage, BLE_HS_ETIMEOUT);
    }
    if (reply.event != expected || reply.status != status) {
        std::printf("EVENT actual=%d expected=%d expected_status=%d\n",
                    static_cast<int>(reply.event), static_cast<int>(expected), status);
        fail(stage, reply.status);
    }
    return reply;
}

bool matches(const ble_gap_disc_desc& candidate) {
    ble_hs_adv_fields fields{};
    return candidate.event_type == BLE_HCI_ADV_RPT_EVTYPE_ADV_IND &&
        ble_hs_adv_parse_fields(&fields, candidate.data, candidate.length_data) == 0 &&
        fields.num_uuids128 == 1 && ble_uuid_cmp(&fields.uuids128[0].u, &dial_service.u) == 0 &&
        fields.name_is_complete && fields.name_len == target.size() &&
        std::memcmp(fields.name, target.data(), target.size()) == 0;
}

int gap(ble_gap_event* event, void*) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            if (matches(event->disc) && ble_gap_disc_cancel() == 0) {
                ble_gap_conn_params params{};
                params.scan_itvl = params.scan_window = 48;
                params.itvl_min = params.itvl_max = 12;  // 15 ms
                params.supervision_timeout = 200;         // 2 s
                const auto rc = ble_gap_connect(address_type, &event->disc.addr, 5000,
                                                &params, gap, nullptr);
                if (rc) {
                    post({Event::connected, rc});
                }
            }
            break;
        case BLE_GAP_EVENT_CONNECT:
            post({Event::connected, event->connect.status, event->connect.conn_handle});
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            post({Event::disconnected, event->disconnect.reason});
            break;
    }
    return 0;
}

int service_result(std::uint16_t, const ble_gatt_error* error, const ble_gatt_svc* svc, void*) {
    Reply reply{Event::service_found, error->status};
    if (svc) {
        reply.first = svc->start_handle;
        reply.last = svc->end_handle;
    }
    post(reply);
    return 0;
}

int characteristic_result(std::uint16_t, const ble_gatt_error* error, const ble_gatt_chr* chr, void*) {
    Reply reply{Event::characteristic_found, error->status};
    if (chr) {
        reply.first = chr->val_handle;
    }
    post(reply);
    return 0;
}

int write_result(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr*, void*) {
    post({Event::written, error->status});
    return 0;
}

int read_result(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr* attr, void*) {
    Reply reply{Event::read, error->status};
    if (!reply.status && (!attr || OS_MBUF_PKTLEN(attr->om) != reply.state.size() ||
        os_mbuf_copydata(attr->om, 0, reply.state.size(), reply.state.data()) != 0)) {
        reply.status = BLE_HS_EBADDATA;
    }
    post(reply);
    return 0;
}

void connect() {
    const auto start = esp_timer_get_time();
    ble_gap_disc_params scan{};
    scan.passive = 1;
    scan.itvl = scan.window = 64;
    started("scan", ble_gap_disc(address_type, 8000, &scan, gap, nullptr));
    handle = next("connect", Event::connected, 0, 14000).first;
    const auto linked = esp_timer_get_time();
    started("service", ble_gattc_disc_svc_by_uuid(handle, &dial_service.u, service_result, nullptr));
    const auto found = next("service", Event::service_found);
    next("services_done", Event::service_found, BLE_HS_EDONE);
    started("dial", ble_gattc_disc_chrs_by_uuid(handle, found.first, found.last, &dial.u,
                                                characteristic_result, nullptr));
    attribute = next("dial", Event::characteristic_found).first;
    next("dial_done", Event::characteristic_found, BLE_HS_EDONE);
    std::printf("CONNECTED scan_link_us=%lld discovery_us=%lld\n", linked - start,
                esp_timer_get_time() - linked);
}

void disconnect() {
    started("terminate", ble_gap_terminate(handle, BLE_ERR_REM_USER_CONN_TERM));
    next("disconnect", Event::disconnected, BLE_HS_HCI_ERR(BLE_ERR_CONN_TERM_LOCAL));
}

void write(unsigned sequence, int percent, int rejection = 0, unsigned length = sizeof(Write)) {
    const auto data = encode({static_cast<std::uint32_t>(sequence), percent});
    const auto start = esp_timer_get_time();
    started("write", ble_gattc_write_flat(handle, attribute, data.data(), length, write_result, nullptr));
    next("ack", Event::written, BLE_HS_ATT_ERR(rejection));
    std::printf("WRITE seq=%u percent=%d bytes=%u att=%d roundtrip_us=%lld\n",
                sequence, percent, length, rejection, esp_timer_get_time() - start);
}

Status read(int expected) {
    started("read", ble_gattc_read(handle, attribute, read_result, nullptr));
    const auto state = next("read", Event::read).state;
    std::printf("READ percent=%d on=%u disconnects=%u cutoffs=%u expiries=%u last_age_ms=%u\n",
                state[value] - 100, state[led], state[disconnects], state[cutoffs],
                state[expiries], state[age_lo] + 256 * state[age_hi]);
    if (state[value] - 100 != expected || state[led] != (expected != 0)) {
        fail("readback", expected);
    }
    return state;
}

[[noreturn]] void drop_peer() {
    connect();
    read(0);
    write(1, 75);
    read(75);
    // Test-only interruption. No GATT zero and no BLE termination request.
    std::puts("DROP restarting");
    std::fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(30));
    esp_restart();
}

void hold() {
    connect();
    const auto initial = read(0);
    auto wake = xTaskGetTickCount();
    for (unsigned sequence = 1; sequence <= 300; ++sequence) {
        write(sequence, 60);
        if (sequence == 256) {
            write(255, 0, bad_sequence);
            write(1, 0, bad_sequence);
            read(60);
        }
        if (sequence < 300 && !xTaskDelayUntil(&wake, pdMS_TO_TICKS(100))) {
            // Avoid a burst of catch-up writes after a slow operation.
            wake = xTaskGetTickCount();
        }
    }
    const auto after = read(60);
    write(301, 0);
    read(0);
    disconnect();
    if (after[expiries] != initial[expiries]) {
        fail("hold", after[expiries]);
    }
    report("central", profile);
    std::puts("END PASS");
}

void check() {
    connect();
    const auto initial = read(0);
    write(1, 80, BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN, 1);
    write(2, 60);
    read(60);
    write(2, 0, bad_sequence);
    write(1, 0, bad_sequence);
    write(3, 101, bad_percent);
    read(60);
    write(3, 0);
    read(0);

    write(4, -25);
    read(-25);
    vTaskDelay(pdMS_TO_TICKS(100));
    write(4, 80, bad_sequence);
    vTaskDelay(pdMS_TO_TICKS(300));
    const auto after = read(0);
    const auto age = after[age_lo] + 256 * after[age_hi];
    if (after[expiries] != static_cast<std::uint8_t>(initial[expiries] + 1) ||
        age < 250 || age > 280) {
        fail("expire", age);
    }

    write(5, 70);
    disconnect();
    connect();
    const auto again = read(0);
    if (again[disconnects] != static_cast<std::uint8_t>(after[disconnects] + 1) ||
        again[cutoffs] != static_cast<std::uint8_t>(after[cutoffs] + 1) ||
        again[expiries] != after[expiries]) {
        fail("cutoff", again[cutoffs]);
    }
    write(1, 10);
    read(10);
    write(2, 0);
    read(0);
    disconnect();
    report("central", profile);
    std::puts("END PASS");
}

#ifdef CONTROL_BENCH
// One interactive run uses a single link. GONE consumes the terminal event
// after a peer reset so a new discovery cannot inherit the disconnect.
bool linked{};
constexpr auto rejected = "COMMAND rejected=state_or_arguments\nEND FAIL";

bool operate(std::string_view line) {
    if (line == "LEAVE") {
        disconnect();
        linked = false;
        std::puts("LEFT");
    } else if (line == "GONE") {
        Reply reply{};
        if (xQueueReceive(replies, &reply, pdMS_TO_TICKS(5000)) != pdPASS) {
            fail("gone", BLE_HS_ETIMEOUT);
        }
        if (reply.event != Event::disconnected || !reply.status ||
            reply.status == BLE_HS_HCI_ERR(BLE_ERR_CONN_TERM_LOCAL)) {
            fail("gone", reply.status);
        }
        linked = false;
        std::printf("GONE reason=%d\n", reply.status);
    } else if (line.starts_with("READ ")) {
        int expected{};
        if (!control::integer(line.substr(5), expected) || expected < -100 || expected > 100) {
            return false;
        }
        read(expected);
    } else if (line.starts_with("WRITE ")) {
        const auto args = line.substr(6);
        const auto end = args.rfind(' ');
        const auto request = control::parse_request(args.substr(0, end));
        unsigned att{};
        if (!request || end == args.npos || !control::integer(args.substr(end + 1), att) ||
            att > 255 || request->percent < -100 || request->percent > 155) {
            return false;
        }
        write(request->sequence, request->percent, att);
    } else {
        return false;
    }
    return true;
}

bool begin_trial(std::string_view line) {
    const auto persistent = line.starts_with("LINK ");
    const auto name = line.substr(persistent ? 5 : 4);
    if (name.size() != target.size() || name.find_first_not_of("0123456789abcdef") != name.npos) {
        return false;
    }
    std::copy_n(name.begin(), target.size(), target.begin());
    connect();
    if (persistent) {
        linked = true;
        return true;
    }
    // Send no zero or read between ATT acknowledgement and termination.
    const auto start = esp_timer_get_time();
    write(1, 75);
    disconnect();
    std::printf("CUT write_to_local_disconnect_us=%lld\n", esp_timer_get_time() - start);
    return true;
}
#endif
}  // namespace

void initialize_role() {
    replies = xQueueCreate(4, sizeof(Reply));
    ESP_ERROR_CHECK(replies ? ESP_OK : ESP_ERR_NO_MEM);
}

void start_role(std::uint8_t own_address_type) {
    address_type = own_address_type;
}

void command(std::string_view line) {
    if (line == "HELLO") {
        report("central", profile);
        return;
    }
#ifdef CONTROL_BENCH
    if (linked || line.starts_with("CUT ") || line.starts_with("LINK ")) {
        const bool ok = linked ? operate(line) : begin_trial(line);
        std::puts(ok ? "END PASS" : rejected);
        return;
    }
#endif
    const auto abrupt = line.starts_with("DROP ");
    const auto sustained = line.starts_with("HOLD ");
    if (abrupt || sustained || line.starts_with("CHECK ")) {
        const auto name = line.substr(abrupt || sustained ? 5 : 6);
        if (name.size() == target.size() && name.find_first_not_of("0123456789abcdef") == std::string_view::npos) {
            std::copy_n(name.begin(), target.size(), target.begin());
            if (abrupt) {
                drop_peer();
            }
            if (sustained) {
                hold();
            } else {
                check();
            }
            return;
        }
    }
#ifdef CONTROL_BENCH
    std::puts(rejected);
#else
    std::puts("COMMANDS HELLO, CHECK <peripheral-id>, HOLD <peripheral-id> or DROP <peripheral-id>");
#endif
}
}  // namespace bench
