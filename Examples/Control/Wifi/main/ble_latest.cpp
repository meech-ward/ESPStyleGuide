#include "ble_latest.hpp"
#include "../../../AirBle/main/bench.hpp"

#include <esp_err.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <host/util/util.h>
#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <services/gap/ble_svc_gap.h>
#include <services/gatt/ble_svc_gatt.h>
#include <sdkconfig.h>
#include <cinttypes>
#include <cstdio>
#include <type_traits>

namespace ble_latest {
namespace {
struct Update {
    std::optional<history::Sample> item;
    int error;
    unsigned number;  // Errors can repeat a sample sequence.
};
static_assert(std::is_trivially_copyable_v<Update>);

QueueHandle_t pending;

// All resources live until reset. Only the NimBLE host runs the code below
// after startup, including GAP changes, ATT reads and notification submission.
std::uint32_t boot{};
char name[9]{};
std::uint8_t address_type{};
std::uint16_t attribute{};
std::uint16_t connection{BLE_HS_CONN_HANDLE_NONE};
bool subscribed{};
std::int64_t retry_at_us{};
Update latest{};
// These retries belong to the current subscription and the newest update only.
struct Retry {
    std::int64_t due_us{};
    unsigned count{};
};
Retry notify_retry;
unsigned session{}, reads{}, queued{}, skipped{}, superseded{}, failed{};

bench::Packet packet(const Update& value) {
    air::Report report{{}, 0, value.error};
    if (value.item) {
        const auto& r = value.item->reading;
        report.sample = air::Sample{boot, value.item->sequence, r.ppm, r.temp_mc,
                                    static_cast<unsigned>(r.rh_milli)};
        report.age_ms = static_cast<std::uint64_t>(esp_timer_get_time() / 1000) - r.time_ms;
    }
    return bench::encode(report);
}

int read_latest(std::uint16_t handle, std::uint16_t, ble_gatt_access_ctxt* context, void*) {
    if (handle != connection || context->op != BLE_GATT_ACCESS_OP_READ_CHR) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    // A read can arrive before the wake. Leave that notification pending.
    Update value{};
    const auto bytes = packet(xQueuePeek(pending, &value, 0) == pdPASS ? value : latest);
    if (os_mbuf_append(context->om, bytes.data(), bytes.size()) != 0) {
        return BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    ++reads;
    return 0;
}

constexpr ble_gatt_chr_def characteristics[] = {
    {.uuid = &bench::reading.u, .access_cb = read_latest, .arg = nullptr, .descriptors = nullptr,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY, .min_key_size = 0,
     .val_handle = &attribute, .cpfd = nullptr},
    {}
};
constexpr ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &bench::service.u, .includes = nullptr,
     .characteristics = characteristics},
    {}
};

int gap(ble_gap_event* event, void*);

void advertise() {
    ble_hs_adv_fields fields{};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &bench::service;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    fields.name = reinterpret_cast<const std::uint8_t*>(name);
    fields.name_len = sizeof(name) - 1;
    fields.name_is_complete = 1;

    ble_gap_adv_params params{};
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    params.itvl_min = 80;
    params.itvl_max = 96;
    int status = ble_gap_adv_set_fields(&fields);
    if (!status) {
        status = ble_gap_adv_start(address_type, nullptr, BLE_HS_FOREVER, &params, gap, nullptr);
    }
    if (!status || !retry_at_us) {
        std::printf("BLE advertise name=%s status=%d\n", name, status);
    }
    retry_at_us = status ? esp_timer_get_time() + 250'000 : 0;
}

int gap(ble_gap_event* event, void*) {
    switch (event->type) {
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status) {
                std::printf("BLE connect_failed status=%d\n", event->connect.status);
                advertise();
                break;
            }
            retry_at_us = 0;
            connection = event->connect.conn_handle;
            subscribed = false;
            notify_retry = {};
            std::printf("BLE connected session=%u\n", ++session);
            break;
        case BLE_GAP_EVENT_SUBSCRIBE:
            if (event->subscribe.conn_handle == connection && event->subscribe.attr_handle == attribute) {
                subscribed = event->subscribe.cur_notify;
                if (!subscribed) {
                    notify_retry = {};
                }
                std::printf("BLE subscribe session=%u enabled=%d\n", session, subscribed);
            }
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == connection) {
                connection = BLE_HS_CONN_HANDLE_NONE;
                subscribed = false;
                notify_retry = {};
                std::printf("BLE disconnected session=%u reason=%d updates=%u reads=%u queued=%u "
                            "skipped=%u superseded=%u failed=%u stack=%u\n",
                            session, event->disconnect.reason, latest.number, reads, queued, skipped,
                            superseded, failed, static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
                advertise();
            }
            break;
        case BLE_GAP_EVENT_ADV_COMPLETE:
            if (event->adv_complete.reason && connection == BLE_HS_CONN_HANDLE_NONE) {
                std::printf("BLE adv_complete reason=%d\n", event->adv_complete.reason);
                advertise();
            }
            break;
    }
    return 0;
}

void publish_pending() {
    const auto previous = latest.number;
    if (xQueueReceive(pending, &latest, 0) == pdPASS) {
        superseded += latest.number - previous - 1;
        notify_retry = {};
        if (latest.error) {
            std::printf("BLE sensor error=%d\n", latest.error);
        }
        if (!subscribed) {
            ++skipped;
            return;
        }
    } else if (!notify_retry.due_us || esp_timer_get_time() < notify_retry.due_us) {
        return;
    }

    // Recalculate age and allocate a new packet on each attempt.
    const auto bytes = packet(latest);
    // NimBLE consumes the buffer even on failure. Success is local submission.
    auto* data = ble_hs_mbuf_from_flat(bytes.data(), bytes.size());
    const int status = data ? ble_gatts_notify_custom(connection, attribute, data) : BLE_HS_ENOMEM;
    if (status) {
        ++failed;
        std::printf("BLE notify_failed session=%u status=%d retry=%u\n",
                    session, status, notify_retry.count);
        if (notify_retry.count < 3) {
            notify_retry.due_us = esp_timer_get_time() + (50'000LL << notify_retry.count);
            ++notify_retry.count;
        } else {
            notify_retry = {};  // Still readable. The subscriber can resynchronize.
        }
    } else {
        notify_retry = {};
        ++queued;
    }
}

void sync() {
    ESP_ERROR_CHECK(ble_hs_util_ensure_addr(0));
    ESP_ERROR_CHECK(ble_hs_id_infer_auto(0, &address_type));
    advertise();
}

void reset(int reason) {
    notify_retry = {};
    subscribed = false;
    connection = BLE_HS_CONN_HANDLE_NONE;
    retry_at_us = 0;
    std::printf("BLE reset reason=%d\n", reason);
}

void run(void*) {
    // This profile runs until reset and never calls nimble_port_stop().
    // Block for a host event or 50 ms, then check the independent mailbox
    // even during sustained GAP traffic. No wake can be lost to a full event queue.
    auto* events = nimble_port_get_dflt_eventq();
    constexpr auto wait = pdMS_TO_TICKS(50);
    static_assert(wait > 0);
    for (;;) {
        if (auto* event = ble_npl_eventq_get(events, wait)) {
            ble_npl_event_run(event);
        }
        if (retry_at_us && esp_timer_get_time() >= retry_at_us) {
            advertise();
        }
        publish_pending();
    }
}
}  // namespace

void start(std::uint32_t nonce) {
    ESP_ERROR_CHECK(nonce ? ESP_OK : ESP_ERR_INVALID_ARG);
    boot = nonce;
    std::snprintf(name, sizeof(name), "%08" PRIx32, CONFIG_CONTROL_BLE_TAG ? std::uint32_t{CONFIG_CONTROL_BLE_TAG} : nonce);
    pending = xQueueCreate(1, sizeof(Update));
    ESP_ERROR_CHECK(pending ? ESP_OK : ESP_ERR_NO_MEM);

    ESP_ERROR_CHECK(nimble_port_init());
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_svc_gap_device_name_set(name));
    ESP_ERROR_CHECK(ble_gatts_count_cfg(services));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(services));
    ble_hs_cfg.reset_cb = reset;
    ble_hs_cfg.sync_cb = sync;
    nimble_port_freertos_init(run);
}

void update(std::optional<history::Sample> item, int error) {
    static unsigned number{};
    const Update value{item, error, ++number};
    xQueueOverwrite(pending, &value);
}
}  // namespace ble_latest
