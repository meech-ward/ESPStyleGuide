// Call only registered callbacks, in the order of a single default event loop.
// The station task runs on a virtual clock after provisioning.
#include "bench_wifi.h"

#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <string_view>

namespace {
Handler handlers[2][2]{};
Task station{};
bool fail_registration{};
unsigned attempts{};
std::int64_t now{}, first_retry{};
std::string_view input{"JOIN test\tdummy_key\n"};

void check(bool ok, std::source_location site = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "Bench Wi-Fi test line %u, attempts %u, time %lld us\n",
                     site.line(), attempts, static_cast<long long>(now));
        std::exit(EXIT_FAILURE);
    }
}

void lease() {
    ip_event_got_ip_t data{{7}};
    handlers[IP_EVENT][IP_EVENT_STA_GOT_IP](nullptr, IP_EVENT, IP_EVENT_STA_GOT_IP, &data);
}

void associate() {
    handlers[WIFI_EVENT][WIFI_EVENT_STA_CONNECTED](nullptr, WIFI_EVENT, WIFI_EVENT_STA_CONNECTED, nullptr);
    check(!bench_wifi_online());
    lease();
    check(bench_wifi_online());
}

void disconnect() {
    const auto before = bench_wifi_generation();
    wifi_event_sta_disconnected_t data{8, -60};
    handlers[WIFI_EVENT][WIFI_EVENT_STA_DISCONNECTED](nullptr, WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, &data);
    check(bench_wifi_generation() == before + 2 && !bench_wifi_online());
    lease(); // Queued behind DISCONNECTED, before the task consumes the retry bit.
    check(!bench_wifi_online());
}
}  // namespace

int esp_event_handler_register(int base, std::int32_t id, Handler handler, void* arg) {
    check(!arg && !handlers[base][id]);
    if (fail_registration && base == WIFI_EVENT && id == WIFI_EVENT_STA_CONNECTED) {
        return ESP_ERR_NO_MEM;
    }
    handlers[base][id] = handler;
    return ESP_OK;
}

int xTaskCreate(Task worker, const char*, unsigned, void*, unsigned, void*) {
    station = worker;
    return pdPASS;
}

EventBits_t xEventGroupWaitBits(EventGroupHandle_t group, EventBits_t mask, int, int, TickType_t) {
    check(attempts == 1 && station);
    check(handlers[IP_EVENT][IP_EVENT_STA_GOT_IP] && handlers[WIFI_EVENT][WIFI_EVENT_STA_CONNECTED]);
    check(handlers[WIFI_EVENT][WIFI_EVENT_STA_DISCONNECTED]);
    lease(); // Before the first association.
    check(!bench_wifi_online());
    associate();
    check(*group & mask);
    return *group;
}

std::int64_t esp_timer_get_time() { return now; }

int esp_wifi_disconnect() {
    check(bench_wifi_online() && attempts == 1);
    disconnect();
    return ESP_OK;
}

int esp_wifi_connect() {
    // One immediate failure costs two seconds. A later association failure
    // costs the rest of the 100 ms USB poll and one second of backoff.
    const std::int64_t expected[]{0, first_retry, first_retry + 2'000'000, first_retry + 3'100'000};
    check(attempts < 4 && now == expected[attempts] && !bench_wifi_online());
    ++attempts;
    return attempts == 2 ? ESP_FAIL : ESP_OK;
}

int usb_serial_jtag_read_bytes(char* data, unsigned count, TickType_t wait) {
    check(count == 1);
    if (!input.empty()) {
        *data = input.front();
        input.remove_prefix(1);
        return 1;
    }

    check(attempts && wait == pdMS_TO_TICKS(100));
    if (now == 100'000) {
        lease(); // Now the retry bit is gone and the task is counting down.
        check(!bench_wifi_online());
    }
    if (now == first_retry + 2'000'000) {
        check(attempts == 3);
        disconnect(); // Association attempt failed asynchronously.
    }
    if (now == first_retry + 3'100'000) {
        check(attempts == 4 && bench_wifi_generation() == 4);
        lease(); // A successful connect request alone is still insufficient.
        check(!bench_wifi_online());
        associate();
        lease(); // DHCP renewal on the same association.
        check(bench_wifi_online() && bench_wifi_generation() == 4);
        std::exit(EXIT_SUCCESS);
    }
    now += wait * 10'000;
    check(now <= first_retry + 3'100'000);
    return 0;
}

int main(int argc, char** argv) {
    check(argc == 2);
    const std::string_view mode{argv[1]};
    if (mode == "registration") {
        fail_registration = true;
        check(bench_wifi_init_station() == ESP_ERR_NO_MEM);
        check(bench_wifi_join() == ESP_ERR_INVALID_STATE && !attempts);
        return 0;
    }
    check(mode == "drop" || mode == "hold");
    check(bench_wifi_start() == ESP_OK && bench_wifi_online());
    input = mode == "drop" ? "DROP\n" : "HOLD\n";
    first_retry = mode == "drop" ? 1'000'000 : 600'000'000;
    station(nullptr);
    std::abort();
}
