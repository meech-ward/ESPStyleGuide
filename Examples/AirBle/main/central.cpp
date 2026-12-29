#include "bench.hpp"

#if defined(AIR_BLE_OBSERVE)
#include "air_ble_observer.hpp"
#endif

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <host/util/util.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdio>
#include <type_traits>

namespace bench {
namespace {
using Name = std::array<char, 8>;
using Millis = std::uint64_t;

Millis now() {
    return esp_timer_get_time() / 1000;
}

// NimBLE owns its buffers until the callback returns. The queue copies only
// values. A callback cookie is an attempt number, never a borrowed pointer.
enum class Kind { watch, stop, hello, reset, peer, scan_end, link, down, service, characteristic,
                  descriptor, subscribed, read, notify };

struct Event {
    Kind kind;
    std::uintptr_t attempt{};
    int status{};
    std::uint16_t handle{};
    std::uint16_t end{};
    Name name{};
    ble_addr_t peer{};
    Packet bytes{};
    Millis received{};
};
static_assert(std::is_trivially_copyable_v<Event>);

QueueHandle_t events;
std::atomic<unsigned> drops{};
// The queue itself can be full. Keep a wakeup-independent record of which
// attempt needs attention. Only the worker calls NimBLE or changes watch state.
std::atomic<std::uintptr_t> missed_notify{}, missed_control{}, missed_link{};
std::atomic<int> missed_reset{};

void post(const Event& event) {
    // Leave space for connection changes, command replies and shutdown.
    const bool data = event.kind == Kind::notify || event.kind == Kind::peer;
    if ((data && uxQueueSpacesAvailable(events) <= 4) || xQueueSend(events, &event, 0) != pdPASS) {
        ++drops;
        switch (event.kind) {
            case Kind::peer: break; // another advertisement or scan can find it
            case Kind::notify: missed_notify = event.attempt; break;
            case Kind::reset: missed_reset = event.status; break;
            case Kind::link:
            case Kind::down: missed_link = event.attempt; break;
            default: missed_control = event.attempt; break;
        }
    }
}

void packet(Event event, const os_mbuf* buffer) {
    event.received = now();
    if (!event.status && (!buffer || OS_MBUF_PKTLEN(buffer) != packet_size ||
        os_mbuf_copydata(buffer, 0, packet_size, event.bytes.data()) != 0)) {
        event.status = BLE_HS_EBADDATA;
    }
    post(event);
}

int gap(ble_gap_event* e, void* cookie) {
    const auto id = reinterpret_cast<std::uintptr_t>(cookie);
    switch (e->type) {
        case BLE_GAP_EVENT_DISC: {
            ble_hs_adv_fields fields{};
            const auto& adv = e->disc;
            Event found{Kind::peer, id};
            if (adv.event_type == BLE_HCI_ADV_RPT_EVTYPE_ADV_IND &&
                ble_hs_adv_parse_fields(&fields, adv.data, adv.length_data) == 0 &&
                fields.num_uuids128 == 1 && ble_uuid_cmp(&fields.uuids128[0].u, &service.u) == 0 &&
                fields.name_is_complete && fields.name_len == found.name.size()) {
                std::copy_n(fields.name, found.name.size(), found.name.begin());
                found.peer = adv.addr;
                post(found);
            }
            break;
        }
        case BLE_GAP_EVENT_DISC_COMPLETE:
            post({Kind::scan_end, id, e->disc_complete.reason});
            break;
        case BLE_GAP_EVENT_CONNECT:
            post({Kind::link, id, e->connect.status, e->connect.conn_handle});
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            post({Kind::down, id, e->disconnect.reason, e->disconnect.conn.conn_handle});
            break;
        case BLE_GAP_EVENT_NOTIFY_RX:
            packet({Kind::notify, id, 0, e->notify_rx.attr_handle}, e->notify_rx.om);
            break;
    }
    return 0;
}

int found_service(std::uint16_t, const ble_gatt_error* error, const ble_gatt_svc* svc, void* arg) {
    Event e{Kind::service, reinterpret_cast<std::uintptr_t>(arg), error->status};
    if (svc) {
        e.handle = svc->start_handle;
        e.end = svc->end_handle;
    }
    post(e);
    return 0;
}

int found_characteristic(std::uint16_t, const ble_gatt_error* error, const ble_gatt_chr* chr, void* arg) {
    Event e{Kind::characteristic, reinterpret_cast<std::uintptr_t>(arg), error->status};
    constexpr auto required = BLE_GATT_CHR_PROP_READ | BLE_GATT_CHR_PROP_NOTIFY;
    if (chr && (chr->properties & required) == required) {
        e.handle = chr->val_handle;
    }
    post(e);
    return 0;
}

int found_descriptor(std::uint16_t, const ble_gatt_error* error, std::uint16_t,
                     const ble_gatt_dsc* dsc, void* arg) {
    Event e{Kind::descriptor, reinterpret_cast<std::uintptr_t>(arg), error->status};
    if (dsc && ble_uuid_u16(&dsc->uuid.u) == BLE_GATT_DSC_CLT_CFG_UUID16) {
        e.handle = dsc->handle;
    }
    post(e);
    return 0;
}

int subscribed(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr*, void* arg) {
    post({Kind::subscribed, reinterpret_cast<std::uintptr_t>(arg), error->status});
    return 0;
}

int read_back(std::uint16_t, const ble_gatt_error* error, ble_gatt_attr* attr, void* arg) {
    packet({Kind::read, reinterpret_cast<std::uintptr_t>(arg), error->status}, attr ? attr->om : nullptr);
    return 0;
}

const char* label(air::State state) {
    using enum air::State;
    switch (state) {
        case setup: return "SETUP";
        case waiting: return "WAITING";
        case live: return "LIVE";
        case stale: return "STALE";
        case offline: return "OFFLINE";
        case invalid: return "INVALID";
        case sensor: return "SENSOR";
    }
    return "INVALID";
}

// One worker serializes commands, GAP events and GATT completions. This profile
// uses a single link, one outstanding GATT request and one characteristic.
class Central {
public:
    explicit Central(std::uint8_t address_type) : address_type_(address_type) {}

    void run() {
        for (;;) {
            Event event{};
            TickType_t wait = pdMS_TO_TICKS(100);
            if (phase_ == Phase::idle) {
                wait = portMAX_DELAY;
            } else if (phase_ == Phase::stream && shown_ != air::State::live && !refresh_) {
                // Quiet streams get a low-rate read even if the first or final
                // notification never made it to this subscriber.
                const auto time = now();
                wait = deadline_ > time ? pdMS_TO_TICKS(deadline_ - time) : 0;
            }
            if (xQueueReceive(events, &event, wait) == pdPASS) {
                handle(event);
            }
            tick();
#if defined(AIR_BLE_OBSERVE)
            observe(subscriptions_, notifications_, snapshot_.sample ? snapshot_.sample->sequence : 0,
                    drops.load(), static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
#endif
        }
    }

private:
    enum class Phase { idle, scan, link, service, characteristic, descriptor,
                       subscribe, read, stream, closing, retry };

    std::uint8_t address_type_;
    Phase phase_{Phase::idle};
    Name name_{};
    ble_addr_t peer_{};
    bool watching_{}, linking_{}, need_address_{};
    bool refresh_{}, notified_during_read_{};
    Millis next_read_{};
    std::uint16_t connection_{BLE_HS_CONN_HANDLE_NONE};
    std::uint16_t first_{}, last_{}, attribute_{}, cccd_{};
    Millis deadline_{};
    unsigned backoff_{250};
    unsigned attempts_{}, links_{}, subscriptions_{}, reads_{}, notifications_{}, ignored_{};
    air::Snapshot snapshot_{};
    int sensor_error_{};
    air::State shown_{};

    void* cookie() const {
        return reinterpret_cast<void*>(static_cast<std::uintptr_t>(attempts_));
    }

    const char* phase() const {
        constexpr const char* names[]{"idle", "scan", "link", "service", "characteristic",
                                      "descriptor", "subscribe", "read", "stream", "closing", "retry"};
        return names[static_cast<unsigned>(phase_)];
    }

    void stats(const char* tag) const {
        std::printf("%s phase=%s attempts=%u links=%u subscriptions=%u reads=%u notifications=%u"
                    " drops=%u ignored=%u stack=%u\n", tag, phase(), attempts_, links_, subscriptions_,
                    reads_, notifications_, drops.load(), ignored_,
                    static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    }

    void show(const char* transport) {
        const auto time = now();
        shown_ = snapshot_.state(time);
        const auto value = snapshot_.sample.value_or(air::Sample{});
        const auto age = snapshot_.sample ? snapshot_.age(time) : 0;
        std::printf("AIR attempt=%u transport=%s state=%s boot=%08x seq=%u ppm=%u temp_mc=%d"
                    " rh_milli=%u age_ms=%u error=%d\n", attempts_, transport, label(shown_),
                    static_cast<unsigned>(value.boot), value.sequence, value.ppm, value.temp_mc,
                    value.rh_milli, static_cast<unsigned>(age), sensor_error_);
    }

    void receive(const Event& e) {
        auto result = decode(e.bytes);
        // A notification may have overtaken the response. Never replace an
        // observed update with an older sample from the same subscription.
        if (e.kind == Kind::read && notified_during_read_ && result) {
            const auto& current = snapshot_.sample;
            const bool older = current && (!result->sample || result->sample->sequence < current->sequence);
            const bool clears_fault = sensor_error_ && !result->error && result->sample == current;
            if (older || clears_fault) {
                ++ignored_;
                return;
            }
        }
        if (result) {
            sensor_error_ = result->error;
        }
        snapshot_.update(result, e.received);
        show(e.kind == Kind::read ? "read" : "notify");
    }

    void read_latest() {
        refresh_ = false;
        notified_during_read_ = false;
        next_read_ = now() + 1000; // bound resync traffic during sustained queue pressure
        start(Phase::read, ble_gattc_read(connection_, attribute_, read_back, cookie()));
    }

    void scan() {
        if (++attempts_ == 0) {
            ++attempts_; // zero means no recorded drop
        }
        first_ = last_ = attribute_ = cccd_ = 0;
        peer_ = {};
        ble_gap_disc_params scan{};
        scan.passive = 1;
        scan.filter_duplicates = 1;
        scan.itvl = scan.window = 64;
        std::printf("SCAN attempt=%u\n", attempts_);
        if (need_address_) {
            int code = ble_hs_synced() ? ble_hs_util_ensure_addr(0) : BLE_HS_ENOTSYNCED;
            if (!code) {
                code = ble_hs_id_infer_auto(0, &address_type_);
            }
            if (code) {
                start(Phase::scan, code);
                return;
            }
            need_address_ = false;
        }
        start(Phase::scan, ble_gap_disc(address_type_, 3000, &scan, gap, cookie()), 4000);
    }

    void start(Phase next, int code, unsigned timeout = 3000) {
        phase_ = next;
        deadline_ = now() + timeout;
        if (code) {
            fail(code);
        }
    }

    void fail(int code) {
        std::printf("RETRY attempt=%u stage=%s code=%d delay_ms=%u\n", attempts_, phase(), code, backoff_);
        if (snapshot_.status != air::State::offline) {
            snapshot_.update(std::unexpected(air::State::offline), now());
            show("link");
        }
        close();
    }

    void close() {
        phase_ = Phase::closing;
        deadline_ = now() + 2500; // allow the 2 s supervision timeout
        // Do not reuse the link or start a new scan until cancellation has
        // settled. A connection can win a race with STOP while linking.
        auto pending = [this](int code) {
            if (code && code != BLE_HS_EALREADY && code != BLE_HS_ENOTCONN) {
                std::printf("CLOSING attempt=%u code=%d\n", attempts_, code);
            }
        };
        if (ble_gap_disc_active()) {
            pending(ble_gap_disc_cancel());
            if (ble_gap_disc_active()) {
                return;
            }
        }
        // NimBLE can clear conn_active before the handle is discoverable.
        // An accepted connect owns this slot until its terminal callback,
        // even if cancellation reports EALREADY. Never guess from a delay.
        if (linking_) {
            if (ble_gap_conn_active()) {
                pending(ble_gap_conn_cancel());
            }
            return;
        }
        ble_gap_conn_desc peer{};
        if (connection_ == BLE_HS_CONN_HANDLE_NONE && ble_gap_conn_find_by_addr(&peer_, &peer) == 0) {
            connection_ = peer.conn_handle;
        }
        if (connection_ != BLE_HS_CONN_HANDLE_NONE && ble_gap_conn_find(connection_, nullptr) == 0) {
            pending(ble_gap_terminate(connection_, BLE_ERR_REM_USER_CONN_TERM));
            return;
        }
        connection_ = BLE_HS_CONN_HANDLE_NONE;
        if (watching_) {
            phase_ = Phase::retry;
            deadline_ = now() + backoff_;
            backoff_ = std::min(4000u, backoff_ * 2);
        } else {
            phase_ = Phase::idle;
            snapshot_ = {};
            sensor_error_ = 0;
            stats("STOPPED");
        }
    }

    void connect(const Event& e) {
        if (e.name != name_) {
            return;
        }
        if (const int code = ble_gap_disc_cancel()) {
            fail(code);
            return;
        }
        peer_ = e.peer;
        ble_gap_conn_params params{};
        params.scan_itvl = params.scan_window = 48;
        params.itvl_min = params.itvl_max = 12;  // 15 ms
        params.supervision_timeout = 200;         // 2 s
        const int code = ble_gap_connect(address_type_, &peer_, 5000, &params, gap, cookie());
        linking_ = code == 0;
        start(Phase::link, code, 6000);
    }

    // Collect a discovery match, then await the procedure's terminal status.
    bool complete(const Event& e, std::uint16_t& match) {
        if (e.status == BLE_HS_EDONE) {
            if (match) {
                return true;
            }
            fail(BLE_HS_ENOENT);
        } else if (e.status) {
            fail(e.status);
        } else if (e.handle && match) {
            fail(BLE_HS_EBADDATA);
        } else if (e.handle) {
            match = e.handle;
        }
        return false;
    }

    void reset(int reason) {
        // NimBLE has already cleared procedures, links and local addresses.
        std::printf("RESET reason=%d\n", reason);
        need_address_ = true;
        linking_ = false;
        connection_ = BLE_HS_CONN_HANDLE_NONE;
        if (phase_ == Phase::closing) {
            close();
        } else if (watching_ && phase_ != Phase::retry) {
            fail(reason);
        }
    }

    void handle(const Event& e) {
        if (e.kind == Kind::reset) {
            reset(e.status);
            return;
        }
        if (e.kind == Kind::hello) {
            report("central", "sense");
            if (watching_) {
                show("status");
            }
            stats("CENTRAL");
            return;
        }
        if (e.kind == Kind::stop) {
            watching_ = false;
            close();
            return;
        }
        if (e.kind == Kind::watch) {
            if (phase_ != Phase::idle) {
                std::puts("WATCH rejected=busy");
                return;
            }
            watching_ = true;
            name_ = e.name;
            backoff_ = 250;
            snapshot_.status = air::State::waiting;
            std::printf("WATCH name=%.8s\n", name_.data());
            scan();
            return;
        }
        if (e.attempt != attempts_ || phase_ == Phase::idle || phase_ == Phase::retry) {
            if (e.attempt == attempts_ && e.kind == Kind::down) {
                // A synchronous GATT failure may have started retry first.
                std::printf("DISCONNECTED attempt=%u reason=%d\n", attempts_, e.status);
            }
            ++ignored_;
            return;
        }
        if (e.kind == Kind::link || e.kind == Kind::down) {
            linking_ = false;
        }
        if (e.kind == Kind::down) {
            connection_ = BLE_HS_CONN_HANDLE_NONE;
            std::printf("DISCONNECTED attempt=%u reason=%d\n", attempts_, e.status);
            if (phase_ == Phase::closing) {
                close();
            } else {
                fail(e.status);
            }
            return;
        }
        if (phase_ == Phase::closing) {
            if (e.kind == Kind::link && !e.status) {
                connection_ = e.handle;
            }
            if (e.kind == Kind::link || e.kind == Kind::scan_end) {
                close();
            }
            return;
        }
        if (e.kind == Kind::notify && e.handle == attribute_ &&
            (phase_ == Phase::subscribe || phase_ == Phase::read || phase_ == Phase::stream)) {
            if (e.status) {
                fail(e.status);
                return;
            }
            ++notifications_;
            if (phase_ == Phase::read) {
                notified_during_read_ = true;
            } else if (phase_ == Phase::stream) {
                deadline_ = now() + 30'000;
            }
            receive(e);
            return;
        }
        if (phase_ == Phase::scan && e.kind == Kind::peer) {
            connect(e);
        } else if (phase_ == Phase::scan && e.kind == Kind::scan_end) {
            fail(e.status ? e.status : BLE_HS_ETIMEOUT);
        } else if (phase_ == Phase::link && e.kind == Kind::link) {
            if (e.status) {
                fail(e.status);
                return;
            }
            ++links_;
            connection_ = e.handle;
            std::printf("CONNECTED attempt=%u\n", attempts_);
            start(Phase::service, ble_gattc_disc_svc_by_uuid(connection_, &service.u, found_service, cookie()));
        } else if (phase_ == Phase::service && e.kind == Kind::service) {
            if (e.handle) {
                last_ = e.end;
            }
            if (complete(e, first_)) {
                start(Phase::characteristic, ble_gattc_disc_chrs_by_uuid(connection_, first_, last_,
                      &reading.u, found_characteristic, cookie()));
            }
        } else if (phase_ == Phase::characteristic && e.kind == Kind::characteristic) {
            if (complete(e, attribute_)) {
                start(Phase::descriptor, ble_gattc_disc_all_dscs(connection_, attribute_, last_,
                      found_descriptor, cookie()));
            }
        } else if (phase_ == Phase::descriptor && e.kind == Kind::descriptor) {
            if (complete(e, cccd_)) {
                constexpr std::uint8_t enable[]{1, 0};
                start(Phase::subscribe, ble_gattc_write_flat(connection_, cccd_, enable, sizeof(enable),
                      subscribed, cookie()));
            }
        } else if (phase_ == Phase::subscribe && e.kind == Kind::subscribed) {
            if (e.status) {
                fail(e.status);
                return;
            }
            ++subscriptions_;
            std::printf("SUBSCRIBED attempt=%u\n", attempts_);
            read_latest();
        } else if (phase_ == Phase::read && e.kind == Kind::read) {
            if (e.status) {
                fail(e.status);
                return;
            }
            ++reads_;
            receive(e);
            phase_ = Phase::stream;
            deadline_ = now() + 30'000;
            backoff_ = 250;
        } else {
            ++ignored_;
        }
    }

    void tick() {
        if (const auto reason = missed_reset.exchange(0)) {
            reset(reason);
        }
        const auto terminal = missed_link.exchange(0);
        const auto control = missed_control.exchange(0);
        const auto reading = missed_notify.exchange(0);
        if (terminal && terminal == attempts_) {
            linking_ = false;
            // The callback proves the transition finished. close() can now
            // find a connection by peer even if its success event was lost.
            if (phase_ == Phase::closing) {
                close();
            }
        }
        if (attempts_ && (terminal == attempts_ || control == attempts_) &&
            phase_ != Phase::idle && phase_ != Phase::closing && phase_ != Phase::retry) {
            fail(BLE_HS_ENOMEM);
        }
        if (reading && reading == attempts_) {
            refresh_ = true;
        }
        if (phase_ == Phase::stream) {
            const auto time = now();
            if (snapshot_.state(time) != shown_) {
                show("timer");
                refresh_ = true;
            }
            if (time >= deadline_ || (refresh_ && time >= next_read_)) {
                read_latest();
            }
        } else if (phase_ != Phase::idle && now() >= deadline_) {
            if (phase_ == Phase::retry) {
                scan();
            } else if (phase_ == Phase::closing) {
                close();
            } else {
                fail(BLE_HS_ETIMEOUT);
            }
        }
    }
};
}  // namespace

// A combined application can keep the other services running if BLE
// resources are unavailable. The standalone fixture requires both.
bool try_initialize_role() {
    events = xQueueCreate(12, sizeof(Event));
    if (!events) {
        return false;
    }
    ble_hs_cfg.reset_cb = [](int reason) { post({Kind::reset, 0, reason}); };
    return true;
}

bool try_start_role(std::uint8_t address_type) {
    static Central central{address_type};
    auto task = [](void*) { central.run(); };
    return xTaskCreate(task, "air_watch", 5120, nullptr, 5, nullptr) == pdPASS;
}

void initialize_role() {
    ESP_ERROR_CHECK(try_initialize_role() ? ESP_OK : ESP_ERR_NO_MEM);
}

void start_role(std::uint8_t address_type) {
    ESP_ERROR_CHECK(try_start_role(address_type) ? ESP_OK : ESP_ERR_NO_MEM);
}

namespace {
enum class Admission { queued, invalid, busy };

Admission enqueue(std::string_view line, TickType_t wait) {
    Event e{Kind::hello};
    if (line == "STOP") {
        e.kind = Kind::stop;
    } else if (line.starts_with("WATCH ") && line.size() == 6 + e.name.size() &&
               line.substr(6).find_first_not_of("0123456789abcdef") == std::string_view::npos) {
        e.kind = Kind::watch;
        std::copy_n(line.data() + 6, e.name.size(), e.name.begin());
    } else if (line != "HELLO") {
        return Admission::invalid;
    }
    return events && xQueueSend(events, &e, wait) == pdPASS ? Admission::queued : Admission::busy;
}
}  // namespace

bool try_command(std::string_view line) {
    return enqueue(line, 0) == Admission::queued;
}

void command(std::string_view line) {
    switch (enqueue(line, pdMS_TO_TICKS(100))) {
        case Admission::queued: break;
        case Admission::invalid: std::puts("COMMANDS HELLO, WATCH <publisher-id> or STOP"); break;
        case Admission::busy: std::puts("COMMAND rejected=busy"); break;
    }
}
}  // namespace bench
