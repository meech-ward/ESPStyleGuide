#include "bench.hpp"
#include "../../Control/Wifi/main/sample.hpp"

#include <driver/gpio.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <nimble/nimble_port.h>
#include <services/gap/ble_svc_gap.h>
#include <services/gatt/ble_svc_gatt.h>

#include <charconv>
#include <cstdio>
#include <cstring>
#include <limits>
#include <type_traits>

#if !CONFIG_CONTROL_USE_SCD4X
#error "The AirBle publisher needs a physical SCD4x"
#endif

namespace bench {
namespace {
// NimBLE's host task owns the connection, subscription and latest reading.
// Only the sampler task opens the I²C bus. Both tasks live until reset.
std::uint8_t address_type{};
std::uint16_t attribute{};
std::uint16_t connection{BLE_HS_CONN_HANDLE_NONE};
char name[9]{"idle"};
bool active{};
bool subscribed{};
unsigned session{};
unsigned disconnects{};
unsigned reads{};
unsigned queued{};
unsigned skipped{};
unsigned failed{};

TaskHandle_t sampler;
unsigned boot{};
unsigned sequence{};
unsigned batch_size{};
unsigned offered{};
air::Report latest{};
std::uint64_t sampled_ms{};

air::Report snapshot() {
    auto result = latest;
    if (result.sample) {
        result.age_ms = static_cast<std::uint64_t>(esp_timer_get_time() / 1000) - sampled_ms;
    }
    return result;
}

int access(std::uint16_t handle, std::uint16_t, ble_gatt_access_ctxt* context, void*) {
    if (handle != connection || context->op != BLE_GATT_ACCESS_OP_READ_CHR) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    const auto report = snapshot();
    const auto packet = encode(report);
    if (os_mbuf_append(context->om, packet.data(), packet.size()) != 0) {
        return BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    ++reads;
    std::printf("AIR read seq=%u age_ms=%llu error=%d\n", sequence,
                static_cast<unsigned long long>(report.age_ms), report.error);
    return 0;
}

constexpr ble_gatt_chr_def characteristics[] = {
    {.uuid = &reading.u, .access_cb = access, .arg = nullptr, .descriptors = nullptr,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY, .min_key_size = 0,
     .val_handle = &attribute, .cpfd = nullptr},
    {}
};
constexpr ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &service.u, .includes = nullptr,
     .characteristics = characteristics},
    {}
};

void notify() {
    if (!subscribed) {
        ++skipped;
        std::printf("AIR skip seq=%u\n", sequence);
        return;
    }
    const auto packet = encode(snapshot());
    // NimBLE consumes the mbuf even on failure. Success means submitted locally.
    auto* bytes = ble_hs_mbuf_from_flat(packet.data(), packet.size());
    const int status = bytes ? ble_gatts_notify_custom(connection, attribute, bytes) : BLE_HS_ENOMEM;
    if (status == 0) {
        ++queued;
    } else {
        ++failed;
    }
    std::printf("AIR notify seq=%u session=%u status=%d\n", sequence, session, status);
}

int gap(ble_gap_event*, void*);

int advertise() {
    ble_gap_adv_params params{};
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    params.itvl_min = 80;  // 50–60 ms
    params.itvl_max = 96;
    return ble_gap_adv_start(address_type, nullptr, BLE_HS_FOREVER, &params, gap, nullptr);
}

void resume() {
    if (active) {
        const int status = advertise();
        active = status == 0;
        std::printf("AIR advertise status=%d\n", status);
    }
}

int disconnect() {
    const int status = ble_gap_terminate(connection, BLE_ERR_REM_USER_CONN_TERM);
    if (status == 0) {
        subscribed = false;
    }
    return status;
}

int gap(ble_gap_event* event, void*) {
    switch (event->type) {
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status != 0) {
                std::printf("AIR connect_failed status=%d\n", event->connect.status);
                resume();
                break;
            }
            connection = event->connect.conn_handle;
            subscribed = false;
            std::printf("AIR connected session=%u\n", ++session);
            if (!active) {
                // A connect completion can race with PAUSE.
                std::printf("AIR cancel status=%d\n", disconnect());
            }
            break;
        case BLE_GAP_EVENT_SUBSCRIBE:
            if (event->subscribe.conn_handle == connection && event->subscribe.attr_handle == attribute) {
                subscribed = active && event->subscribe.cur_notify;
                std::printf("AIR subscribe session=%u enabled=%d\n", session, subscribed);
            }
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == connection) {
                connection = BLE_HS_CONN_HANDLE_NONE;
                subscribed = false;
                ++disconnects;
                std::printf("AIR disconnected session=%u reason=%d\n", session, event->disconnect.reason);
                resume();
            }
            break;
    }
    return 0;
}

int start(const char* id) {
    if (active || connection != BLE_HS_CONN_HANDLE_NONE) {
        return BLE_HS_EBUSY;
    }
    ble_hs_adv_fields fields{};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &service;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    fields.name = reinterpret_cast<const std::uint8_t*>(id);
    fields.name_len = sizeof(name) - 1;
    fields.name_is_complete = 1;
    if (const int status = ble_svc_gap_device_name_set(id)) {
        return status;
    }
    if (const int status = ble_gap_adv_set_fields(&fields)) {
        return status;
    }
    if (const int status = advertise()) {
        return status;
    }
    std::memcpy(name, id, sizeof(name));
    active = true;
    return 0;
}

int pause() {
    active = false;
    if (connection != BLE_HS_CONN_HANDLE_NONE) {
        return disconnect();
    }
    const auto status = ble_gap_adv_stop();
    return status == BLE_HS_EALREADY ? 0 : status;
}

enum class Action { hello, start, drop, pause, sample, offer, done };

struct Message {
    Action action;
    char id[9]{};
    unsigned count{};
    history::Reading value{};
    int error{};
};
static_assert(std::is_trivially_copyable_v<Message>);

QueueHandle_t inbox;
ble_npl_event wake;

// Only the console and sampler post. NimBLE coalesces wakeups, so the
// callback drains the queue. Retry a wake if the host event queue was full.
void post(const Message& message) {
    while (xQueueSend(inbox, &message, pdMS_TO_TICKS(100)) != pdPASS) {
        ble_npl_eventq_put(nimble_port_get_dflt_eventq(), &wake);
    }
    do {
        ble_npl_eventq_put(nimble_port_get_dflt_eventq(), &wake);
        if (ble_npl_event_is_queued(&wake)) {
            break;
        }
        if (uxQueueMessagesWaiting(inbox)) {
            vTaskDelay(1);
        }
    } while (uxQueueMessagesWaiting(inbox));
}

void acquire(void*) {
    while (true) {
        const auto count = ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        const auto status = sample(count, [](history::Reading value) {
            post({.action = Action::offer, .value = value});
        });
        post({.action = Action::done, .error = status});
    }
}

void offer(history::Reading value) {
    ++offered;
    sampled_ms = value.time_ms;
    latest = {.sample = air::Sample{boot, ++sequence, value.ppm, value.temp_mc,
                                    static_cast<unsigned>(value.rh_milli)}, .age_ms = 0, .error = 0};
    std::printf("AIR offer boot=%08x seq=%u ppm=%u temp_mc=%d rh_milli=%d time_ms=%llu\n",
                boot, sequence, value.ppm, value.temp_mc, value.rh_milli,
                static_cast<unsigned long long>(value.time_ms));
    notify();
}

void handle(const Message& message) {
    switch (message.action) {
        case Action::hello:
            report("peripheral", name);
            std::printf("AIR stats boot=%08x name=%s active=%d connected=%d subscribed=%d busy=%d "
                        "seq=%u reads=%u queued=%u skipped=%u failed=%u disconnects=%u sample_stack=%u\n",
                        boot, name, active, connection != BLE_HS_CONN_HANDLE_NONE, subscribed,
                        batch_size != 0, sequence, reads, queued, skipped, failed, disconnects,
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(sampler)));
            break;
        case Action::start:
            std::printf("AIR start name=%s status=%d\n", message.id, start(message.id));
            break;
        case Action::drop:
            std::printf("AIR drop status=%d\n",
                        connection == BLE_HS_CONN_HANDLE_NONE ? BLE_HS_ENOTCONN : disconnect());
            break;
        case Action::pause:
            std::printf("AIR pause status=%d\n", pause());
            break;
        case Action::sample:
            if (batch_size || message.count > std::numeric_limits<unsigned>::max() - sequence ||
                xTaskNotify(sampler, message.count, eSetValueWithoutOverwrite) != pdPASS) {
                std::puts("AIR refused");
                break;
            }
            batch_size = message.count;
            offered = 0;
            std::printf("AIR begin count=%u first=%u\n", batch_size, sequence + 1);
            break;
        case Action::offer:
            offer(message.value);
            break;
        case Action::done:
            if (message.error) {
                latest.error = message.error;
                notify();
            }
            std::printf("AIR done count=%u offered=%u error=%d\n", batch_size, offered, message.error);
            batch_size = 0;
            break;
    }
}

void process(ble_npl_event*) {
    Message message{};
    while (xQueueReceive(inbox, &message, 0) == pdPASS) {
        handle(message);
    }
    std::fflush(stdout);
}
}  // namespace

void initialize_role() {
    // XIAO ESP32-C6 onboard antenna.
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_3, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_3, GPIO_MODE_OUTPUT));
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_14, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_14, GPIO_MODE_OUTPUT));

    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(services));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(services));
}

void start_role(std::uint8_t own_address_type) {
    address_type = own_address_type;
    do {
        boot = esp_random();
    } while (!boot);
    inbox = xQueueCreate(4, sizeof(Message));
    ESP_ERROR_CHECK(inbox ? ESP_OK : ESP_ERR_NO_MEM);
    ble_npl_event_init(&wake, process, nullptr);
    ESP_ERROR_CHECK(xTaskCreate(acquire, "scd40", 6144, nullptr, 4, &sampler) == pdPASS
                        ? ESP_OK : ESP_ERR_NO_MEM);
}

void command(std::string_view line) {
    if (line == "HELLO") {
        post({Action::hello});
    } else if (line == "DROP") {
        post({Action::drop});
    } else if (line == "PAUSE") {
        post({Action::pause});
    } else if (line.starts_with("START ") && line.size() == 14 &&
               line.substr(6).find_first_not_of("0123456789abcdef") == std::string_view::npos) {
        Message message{Action::start};
        std::memcpy(message.id, line.data() + 6, 8);
        post(message);
    } else if (line.starts_with("SAMPLE ")) {
        Message message{Action::sample};
        const auto end = line.data() + line.size();
        const auto result = std::from_chars(line.data() + 7, end, message.count);
        if (result.ec != std::errc{} || result.ptr != end || !message.count || message.count > 10'000) {
            std::puts("AIR refused");
            return;
        }
        post(message);
    } else {
        std::puts("COMMANDS HELLO START <8 hex> SAMPLE <1-10000> DROP PAUSE");
    }
}
}  // namespace bench
