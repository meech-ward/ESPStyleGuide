// Adapted from the room-monitor bench peer. The USB console owns the
// connection and starts at most one GATT operation at a time.
#include "central.hpp"
#include "../../main/ble_wire.hpp"

#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <type_traits>
#include <optional>

namespace peer {
namespace {
using namespace room::ble;

enum class Event { connected, service, setting, read, written, down, reset };
struct Reply {
    Event event;
    void* attempt;
    int rc;
    std::uint16_t handle{};
    std::uint16_t end{};
    Status data{};
};
static_assert(std::is_trivially_copyable_v<Reply>);

QueueHandle_t replies;
std::uint8_t address_type{};
std::uintptr_t generation{};
std::uint16_t link{BLE_HS_CONN_HANDLE_NONE}, attribute{};
std::optional<Version> observed;
bool watching{};
std::int64_t retry_at{};
int backoff_ms{500};

void* attempt() {
    // An integer cookie, never a pointer into the connection owner's stack.
    return reinterpret_cast<void*>(generation);
}

void post(const Reply& reply) {
    // At most a service match, its completion, link loss and a reset.
    if (xQueueSend(replies, &reply, 0) != pdPASS) {
        std::abort();
    }
}

bool matches(const ble_gap_disc_desc& adv) {
    ble_hs_adv_fields fields{};
    return adv.event_type == BLE_HCI_ADV_RPT_EVTYPE_ADV_IND &&
           !ble_hs_adv_parse_fields(&fields, adv.data, adv.length_data) &&
           fields.num_uuids128 == 1 && !ble_uuid_cmp(&fields.uuids128[0].u, &service_id.u) &&
           fields.name_is_complete && fields.name_len == sizeof(name) - 1 &&
           !std::memcmp(fields.name, name, fields.name_len);
}

int gap(ble_gap_event* event, void* id) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            if (matches(event->disc) && ble_gap_disc_cancel() == 0) {
                ble_gap_conn_params params{};
                params.scan_itvl = params.scan_window = 48;
                params.itvl_min = params.itvl_max = 12;
                params.supervision_timeout = 200;
                const int rc = ble_gap_connect(address_type, &event->disc.addr, 5000, &params, gap, id);
                if (rc) {
                    post({Event::connected, id, rc});
                }
            }
            break;
        case BLE_GAP_EVENT_DISC_COMPLETE:
            post({Event::connected, id, BLE_HS_ETIMEOUT});
            break;
        case BLE_GAP_EVENT_CONNECT:
            post({Event::connected, id, event->connect.status, event->connect.conn_handle});
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            post({Event::down, id, event->disconnect.reason, event->disconnect.conn.conn_handle});
            break;
    }
    return 0;
}

int service_found(std::uint16_t, const ble_gatt_error* error, const ble_gatt_svc* svc, void* id) {
    Reply result{Event::service, id, error->status};
    if (svc) {
        result.handle = svc->start_handle;
        result.end = svc->end_handle;
    }
    post(result);
    return 0;
}

int setting_found(std::uint16_t, const ble_gatt_error* error, const ble_gatt_chr* chr, void* id) {
    Reply result{Event::setting, id, error->status};
    constexpr auto required = BLE_GATT_CHR_PROP_READ | BLE_GATT_CHR_PROP_WRITE;
    if (chr && (chr->properties & required) == required) {
        result.handle = chr->val_handle;
    }
    post(result);
    return 0;
}

int read_back(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr* attr, void* id) {
    Reply result{Event::read, id, error->status};
    auto* buffer = attr ? attr->om : nullptr;
    if (!result.rc && (!buffer || OS_MBUF_PKTLEN(buffer) != result.data.size() ||
        os_mbuf_copydata(buffer, 0, result.data.size(), result.data.data()))) {
        result.rc = BLE_HS_EBADDATA;
    }
    post(result);
    return 0;
}

int written(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr*, void* id) {
    post({Event::written, id, error->status});
    return 0;
}

bool linked() {
    return link != BLE_HS_CONN_HANDLE_NONE;
}

void lost(int reason) {
    std::printf("DOWN reason=%d\n", reason);
    link = BLE_HS_CONN_HANDLE_NONE;
    attribute = 0;
    observed.reset();
    retry_at = esp_timer_get_time() + backoff_ms * 1000;
}

[[noreturn]] void abort_session() {
    // An orphaned operation could still complete. This dedicated console
    // restarts rather than accepting another edit with unknown ownership.
    std::puts("ABORT session_lost check_setting_before_retry");
    std::fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(100));
    esp_restart();
}

Reply wait_for(Event wanted, unsigned ms = 3500) {
    Reply reply{};
    for (;;) {
        if (xQueueReceive(replies, &reply, pdMS_TO_TICKS(ms)) != pdPASS || reply.event == Event::reset) {
            abort_session();
        }
        if (reply.attempt != attempt()) {
            continue;
        }
        if (reply.event == Event::down) {
            lost(reply.rc);
            if (wanted != Event::down) {
                return {wanted, attempt(), BLE_HS_ENOTCONN};
            }
        }
        if (reply.event == wanted) {
            return reply;
        }
        if (wanted != Event::down) {
            abort_session();
        }
    }
}

bool disconnect() {
    if (linked()) {
        const int rc = ble_gap_terminate(link, BLE_ERR_REM_USER_CONN_TERM);
        if (rc && rc != BLE_HS_ENOTCONN && rc != BLE_HS_EALREADY) {
            abort_session();
        }
        wait_for(Event::down);
    }
    return true;
}

bool failed(const char* operation, int rc) {
    std::printf("FAIL stage=%s status=%d\n", operation, rc);
    disconnect();
    return false;
}

bool read(bool arm) {
    observed.reset();
    const auto start = esp_timer_get_time();
    if (const auto rc = ble_gattc_read(link, attribute, read_back, attempt())) {
        return failed("read_start", rc);
    }
    const auto reply = wait_for(Event::read);
    if (reply.rc) {
        return failed("read", reply.rc);
    }
    const auto& bytes = reply.data;
    const auto limit = get<std::uint16_t>(bytes, 12);
    const auto flags = bytes[16];
    if (bytes[19] != 1 || bytes[17] >= warnings.size() || bytes[18] >= outcomes.size() ||
        flags > 31 || (limit != unknown_limit && !room::valid_limit(limit)) ||
        (limit == unknown_limit && !(flags & uncertain))) {
        return failed("decode", BLE_HS_EBADDATA);
    }
    const auto v = version(bytes);
    if (arm) {
        observed = v;
    }
    std::printf("READ boot=%016llx revision=%u limit=%d default=%d ppm=%d fault=%d "
                "warning=%s latest=%s storage_fault=%d uncertain=%d armed=%d roundtrip_us=%lld\n",
                static_cast<unsigned long long>(v.boot), unsigned(v.revision),
                limit == unknown_limit ? -1 : int(limit), !!(flags & fallback),
                (flags & reading) ? int(get<std::uint16_t>(bytes, 14)) : -1, !!(flags & fault),
                label(warnings[bytes[17]]), label(outcomes[bytes[18]]), !!(flags & storage_fault),
                !!(flags & uncertain), int(arm),
                esp_timer_get_time() - start);
    return true;
}

bool discover(Event event, int rc, Reply& match) {
    if (rc) {
        return failed("discovery_start", rc);
    }
    match = wait_for(event);
    if (match.rc || !match.handle) {
        return failed("discovery", match.rc);
    }
    const auto done = wait_for(event);
    if (done.rc != BLE_HS_EDONE) {
        return failed("discovery_end", done.rc);
    }
    return true;
}

bool connect() {
    if (++generation == 0) {
        abort_session();
    }
    ble_gap_disc_params scan{};
    scan.passive = 1;
    scan.itvl = scan.window = 64;
    if (const auto rc = ble_gap_disc(address_type, 4000, &scan, gap, attempt())) {
        return failed("scan", rc);
    }
    const auto result = wait_for(Event::connected, 11000);
    if (result.rc) {
        return failed("connect", result.rc);
    }
    link = result.handle;
    Reply service{}, setting{};
    if (!discover(Event::service, ble_gattc_disc_svc_by_uuid(link, &service_id.u, service_found, attempt()), service) ||
        !discover(Event::setting, ble_gattc_disc_chrs_by_uuid(link, service.handle, service.end,
                                        &setting_id.u, setting_found, attempt()), setting)) {
        return false;
    }
    attribute = setting.handle;
    if (!read(false)) {
        return false;
    }
    std::puts("CONNECTED target=RoomAir");
    backoff_ms = 500;
    return true;
}

bool set(std::string_view value) {
    if (!observed) {
        std::puts("SET needs=READ");
        return false;
    }
    std::uint16_t ppm{};
    const auto end = value.data() + value.size();
    const auto [next, ec] = std::from_chars(value.data(), end, ppm);
    if (ec != std::errc{} || next != end) {
        return false;
    }
    const auto bytes = edit(*observed, ppm);
    observed.reset();
    const auto start = esp_timer_get_time();
    if (const auto rc = ble_gattc_write_flat(link, attribute, bytes.data(), bytes.size(), written, attempt())) {
        return failed("write_start", rc);
    }
    const int rc = wait_for(Event::written).rc;
    if (rc && (rc < BLE_HS_ATT_ERR(1) || rc > BLE_HS_ATT_ERR(255))) {
        return failed("write_unconfirmed", rc);
    }
    const auto att = rc & 255;
    std::printf("SET ppm=%u att=%d roundtrip_us=%lld\n", unsigned(ppm), att, esp_timer_get_time() - start);
    return att == 0;
}

void drain() {
    Reply reply{};
    while (xQueueReceive(replies, &reply, 0) == pdPASS) {
        if (reply.event == Event::reset) {
            abort_session();
        }
        if (reply.attempt == attempt() && reply.event == Event::down && linked()) {
            lost(reply.rc);
        }
    }
}
}  // namespace

void initialize() {
    replies = xQueueCreate(6, sizeof(Reply));
    ESP_ERROR_CHECK(replies ? ESP_OK : ESP_ERR_NO_MEM);
    ble_hs_cfg.reset_cb = [](int reason) { post({Event::reset, nullptr, reason}); };
}

void start(std::uint8_t own_address_type) {
    address_type = own_address_type;
}

void tick() {
    drain();
    if (watching && !linked() && esp_timer_get_time() >= retry_at) {
        if (!connect()) {
            retry_at = esp_timer_get_time() + backoff_ms * 1000;
            backoff_ms = std::min(backoff_ms * 2, 8000);
        }
        std::fflush(stdout);
    }
}

bool command(std::string_view line) {
    drain();
    if (line == "ID") {
        identify(name, linked());
        return true;
    }
    if (line == "DISCONNECT") {
        watching = false;
        return disconnect();
    }
    if (line == "CONNECT") {
        watching = true;
        retry_at = 0;
        tick();
        return linked();
    }
    if (!linked()) {
        return failed("offline", BLE_HS_ENOTCONN);
    }
    if (line == "READ") {
        return read(true);
    }
    return line.starts_with("SET ") && set(line.substr(4));
}
}  // namespace peer
