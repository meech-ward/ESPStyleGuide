#include "bench.hpp"
#include "../../control.hpp"

#include <driver/gpio.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <services/gap/ble_svc_gap.h>
#include <services/gatt/ble_svc_gatt.h>

#include <cstdio>

namespace bench {
namespace {
constexpr auto user_led = GPIO_NUM_15;
std::uint8_t address_type{};
char name[9]{};

// NimBLE host task only. The LED deadline below also has an independent
// consumer, so a stalled connection need not be disconnected to turn it off.
control::Control owner;
unsigned generation{};
std::uint16_t connection{BLE_HS_CONN_HANDLE_NONE};

struct Output {
    control::Command command{};
    unsigned dropped{};
    unsigned stopped{};
    unsigned expired{};
    unsigned last_age_ms{};
};

portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
Output output;

control::Time now() {
    return control::Time{esp_timer_get_time() / 1000};
}

void set_output(control::Command command) {
    ESP_ERROR_CHECK(gpio_set_level(user_led, command.percent == 0));
    output.command = command;
}

void expire(void*) {
    portENTER_CRITICAL(&lock);
    const auto time = now();
    if (output.command.percent && output.command.at(time) == 0) {
        const auto age = time - output.command.received;
        set_output({});
        ++output.expired;
        output.last_age_ms = static_cast<unsigned>(age.count());
    }
    portEXIT_CRITICAL(&lock);
}

Status snapshot() {
    portENTER_CRITICAL(&lock);
    const auto observed = gpio_get_level(user_led) == 0;
    const auto state = output;
    portEXIT_CRITICAL(&lock);
    return {static_cast<std::uint8_t>(state.command.percent + 100), observed,
            static_cast<std::uint8_t>(state.dropped), static_cast<std::uint8_t>(state.stopped),
            static_cast<std::uint8_t>(state.expired), static_cast<std::uint8_t>(state.last_age_ms),
            static_cast<std::uint8_t>(state.last_age_ms >> 8)};
}

int access(std::uint16_t handle, std::uint16_t, ble_gatt_access_ctxt* context, void*) {
    const auto received = now();
    if (handle != connection) {
        return stale;
    }
    if (context->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        const auto state = snapshot();
        return os_mbuf_append(context->om, state.data(), state.size()) == 0
            ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    Write bytes{};
    if (context->op != BLE_GATT_ACCESS_OP_WRITE_CHR ||
        OS_MBUF_PKTLEN(context->om) != bytes.size() ||
        os_mbuf_copydata(context->om, 0, bytes.size(), bytes.data()) != 0) {
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }
    const auto input = decode(bytes);
    portENTER_CRITICAL(&lock);
    const auto accepted = owner.request(generation, input, received, now());
    if (accepted) {
        set_output(*accepted);
    }
    portEXIT_CRITICAL(&lock);
    if (!accepted) {
        switch (accepted.error()) {
            case control::Rejection::out_of_order: return bad_sequence;
            case control::Rejection::out_of_range: return bad_percent;
            default: return stale;
        }
    }
    return 0;
}

constexpr ble_gatt_chr_def characteristics[] = {
    {.uuid = &dial.u, .access_cb = access, .arg = nullptr, .descriptors = nullptr,
     .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE, .min_key_size = 0,
     .val_handle = nullptr, .cpfd = nullptr},
    {}
};
constexpr ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &dial_service.u, .includes = nullptr,
     .characteristics = characteristics},
    {}
};

void advertise();

int gap(ble_gap_event* event, void*) {
    switch (event->type) {
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status == 0) {
                connection = event->connect.conn_handle;
                generation = owner.connect();
            } else {
                advertise();
            }
            break;
        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == connection) {
                owner.disconnect(generation);
                connection = BLE_HS_CONN_HANDLE_NONE;
                portENTER_CRITICAL(&lock);
                ++output.dropped;
                output.stopped += output.command.percent != 0;
                set_output({});
                portEXIT_CRITICAL(&lock);
                advertise();
            }
            break;
    }
    return 0;
}

void advertise() {
    ble_gap_adv_params params{};
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    params.itvl_min = 80;  // 50–60 ms
    params.itvl_max = 96;
    ESP_ERROR_CHECK(ble_gap_adv_start(address_type, nullptr, BLE_HS_FOREVER, &params, gap, nullptr));
}
}  // namespace

void initialize_role() {
    ESP_ERROR_CHECK(gpio_set_level(user_led, 1));
    ESP_ERROR_CHECK(gpio_set_direction(user_led, GPIO_MODE_INPUT_OUTPUT));
    // XIAO C6 onboard antenna, switch enabled and onboard position selected.
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_3, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_3, GPIO_MODE_OUTPUT));
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_14, 0));
    ESP_ERROR_CHECK(gpio_set_direction(GPIO_NUM_14, GPIO_MODE_OUTPUT));

    std::snprintf(name, sizeof(name), "%08x", static_cast<unsigned>(esp_random()));
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_svc_gap_device_name_set(name));
    ESP_ERROR_CHECK(ble_gatts_count_cfg(services));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(services));
}

void start_role(std::uint8_t own_address_type) {
    address_type = own_address_type;
    // The timer and its static output state live until reboot.
    esp_timer_handle_t timer{};
    esp_timer_create_args_t args{};
    args.callback = expire;
    args.name = "dial";
    args.skip_unhandled_events = true;
    ESP_ERROR_CHECK(esp_timer_create(&args, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 5000));

    ble_hs_adv_fields fields{};
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &dial_service;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    fields.name = reinterpret_cast<const std::uint8_t*>(name);
    fields.name_len = sizeof(name) - 1;
    fields.name_is_complete = 1;
    ESP_ERROR_CHECK(ble_gap_adv_set_fields(&fields));
    advertise();
}

void command(std::string_view line) {
    if (line == "HELLO") {
        report("peripheral", name);
        const auto state = snapshot();
        std::printf("LED percent=%d on=%u disconnects=%u cutoffs=%u expiries=%u last_age_ms=%u\n",
                    state[value] - 100, state[led], state[disconnects], state[cutoffs],
                    state[expiries], state[age_lo] + 256 * state[age_hi]);
    } else {
        std::puts("COMMANDS HELLO");
    }
}
}  // namespace bench
