// Run the application entry point. Only the scheduler, physical bus, system
// setup and external services are substituted. Exit at a checked retry point.
#include "archive.hpp"
#include "ble.hpp"
#include "protocol.hpp"
#include "settings.hpp"
#include "web.hpp"
#include "transfer.hpp"
#include "bus.hpp"
#include "../../AirDisplay/main/gauge.hpp"

#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>

extern "C" void app_main();

namespace {
using namespace std::literals;
std::string_view scenario;
constexpr std::uint64_t boot = 0x0fedcba123456789;
Task sampler{};
room::Service* owner{};
bool station{}, archive_started{}, sampling{}, ble{}, clock_set{}, joined{}, web{};
unsigned offered{}, retries{};
bool captured{};
air::Snapshot panel;

void poll(air::State expected) {
    const auto now = static_cast<std::uint64_t>(esp_timer_get_time() / 1000);
    char data[192];
    const auto response = room::display(data, owner->snapshot(), now);
    assert(response);
    panel.update(air::parse(*response), now);
    const auto view = air::make_view(panel, air::Page::co2, now);
    assert(view.state == expected && view.sample && view.sample->boot == boot);
    assert(view.sample->sequence == offered && view.sample->ppm == 500);
    std::printf("PANEL seq=%u status=%s age=%u\n", offered, air::label(view.state), view.age_s);
}

void inspect_delay(TickType_t ticks) {
    assert(sensor_bus::ticks < pdMS_TO_TICKS(90'000));
    if (offered == 5 && !captured) {
        // The delivery outcomes are scripted in Archive/test_reconcile.py.
        // Encode the live sensor state through the same path as GET /api.
        const room::Metrics totals{.sent = 1, .dropped = 2, .failed = 2, .retries = 1};
        const auto now = static_cast<std::uint64_t>(esp_timer_get_time() / 1000);
        char bytes[640];
        const auto status = room::json(bytes, owner->snapshot(), now, room::Outcome::none, totals);
        assert(status && !status->empty());
        std::printf("API %s\n", bytes);
        captured = true;
    }
    if (ticks != pdMS_TO_TICKS(2000)) {
        return;
    }
    ++retries;
    const auto state = owner->snapshot();
    poll(air::State::sensor);
    assert(state.sensor_error && !state.streak);
    if (retries <= 2) {
        assert(offered == 3 && state.sensor_error == ESP_ERR_INVALID_RESPONSE);
        assert(sensor_bus::opened == 1 && sensor_bus::context);
        if (retries == 2) {
            sensor_bus::present = true;
        }
        return;
    }
    assert(retries == 3 && offered == 5 && captured && state.sensor_error == ESP_ERR_TIMEOUT);
    assert(sensor_bus::opened == 2 && !sensor_bus::context && !sensor_bus::bus);
    std::puts("APP PASS outage, failed cleanup, fresh owner, stalled conversion");
    std::exit(EXIT_SUCCESS);
}
}  // namespace

void esp_fill_random(void* data, std::size_t size) {
    assert(size == sizeof(boot));
    std::memcpy(data, &boot, size);
}

room::Lookup room::Settings::restore() {
    assert(station);
    return 400;
}

room::Save room::Settings::write(std::uint16_t value) {
    assert(value == 450);
    return {};
}

esp_err_t bench_wifi_init_station() {
    assert(!station);
    station = true;
    return scenario == "station" ? ESP_FAIL : ESP_OK;
}

esp_err_t room::archive::start() {
    assert(station && !archive_started);
    archive_started = true;
    return scenario == "archive" ? ESP_ERR_NO_MEM : ESP_OK;
}

int xTaskCreate(Task task, const char* name, unsigned, void* arg, unsigned, void*) {
    assert(archive_started && !sampling && !arg && name == "room_sensor"sv);
    sampling = true;
    if (scenario == "memory") {
        return 0;
    }
    sampler = task;
    return pdPASS;
}

esp_err_t room::start_ble(Service& service) {
    assert(sampling && !ble && !clock_set && !owner);
    owner = &service;
    ble = true;
    return scenario == "ble" ? ESP_ERR_NO_MEM : ESP_OK;
}

void telemetry::sync_clock() {
    assert(ble && !clock_set);
    if (scenario == "unprovisioned") {
        sampler(nullptr);  // Exercise conversions before any credentials.
        std::abort();
    }
    clock_set = true;
}

esp_err_t bench_wifi_join() {
    assert(clock_set && !joined);
    joined = true;
    return scenario == "join" ? ESP_FAIL : ESP_OK;
}

esp_err_t room::start_web(Service& service) {
    assert(&service == owner && joined && !web);
    web = true;
    return ESP_OK;
}

room::archive::Offer room::archive::offer(std::uint64_t token, const Reading& r) {
    assert(token == boot && r.sequence == ++offered);
    assert(r.time_ms == static_cast<std::uint64_t>(esp_timer_get_time() / 1000));
    assert(r.ppm == 500 && r.temp_mc == 25'003 && r.rh_milli == 37'002);
    const auto state = owner->snapshot();
    const auto high = state.warning(r.time_ms);
    if (scenario == "unprovisioned") {
        assert(!web && !clock_set && !joined && !state.sensor_error);
        if (offered == 2) {
            assert(high == room::Warning::active);
            std::puts("APP PASS two readings before CLOCK and JOIN");
            std::exit(EXIT_SUCCESS);
        }
        return Offer::no_source;
    }
    assert(web && !state.sensor_error && state.reading->sequence == offered);
    poll(air::State::live);
    if (offered == 1) {
        // A new limit wins between recording and logging conversion one.
        assert(high == Warning::pending && state.revision == 1);
        assert(command(*owner, "SET 0fedcba123456789 1 450") == Outcome::saved);
        assert(owner->snapshot().warning(r.time_ms) == Warning::awaiting);
        return Offer::no_source;
    }
    assert(state.revision == 2 && state.limit == 450);
    assert(high == (offered % 2 ? Warning::active : Warning::pending));
    if (offered == 3) {
        sensor_bus::present = false;
        return Offer::full;
    }
    if (offered == 5) {
        sensor_bus::stalled = true;
    }
    return Offer::queued;
}

int main(int argc, char** argv) {
    assert(argc == 2);
    scenario = argv[1];
    sensor_bus::after_delay = inspect_delay;
    app_main();
    assert(station && archive_started && sampling);
    if (scenario == "station") {
        assert(sampler && !ble && !joined && !web);
    } else {
        assert(ble && joined && web == (scenario != "join"));
        if (scenario == "memory") {
            assert(!sampler && owner->snapshot().sensor_error == ESP_ERR_NO_MEM);
        } else {
            assert(sampler);
        }
    }
    if (scenario == "combined") {
        sampler(nullptr);
        std::abort();
    }
    assert(scenario != "unprovisioned");
    std::printf("APP PASS startup=%s\n", argv[1]);
}
