#include "sample.hpp"
#include "Fakes/bus.hpp"

#include <cassert>
#include <cstdio>
#include <initializer_list>
#include <string_view>

using namespace sensor_bus;

namespace {
unsigned unplug_at{};

void publish(history::Reading value) {
    assert(value.ppm == 500 && value.temp_mc == 25'003 && value.rh_milli == 37'002);
    assert(value.time_ms == static_cast<unsigned>(esp_timer_get_time() / 1000));
    if (++published == unplug_at) {
        present = false;
        unplug_at = 0;
    }
}

void batch(unsigned requested, esp_err_t expected, unsigned offered) {
    published = 0;
    const auto result = sample(requested, publish);
    assert(result == expected && published == offered);
    if (expected == ESP_OK) {
        assert(!measuring && !context && !device && !bus);
    }
}
}  // namespace

void check_nack(std::string_view scenario) {
    if (scenario == "recover") {
        batch(4, ESP_ERR_INVALID_RESPONSE, 2);
        assert(context && device && bus && measuring && retry_stop && target == 0x62);
        batch(3, ESP_OK, 3);
        assert(!retry_stop && opened == 2 && probes == 1 && changes == 2);
        return;
    }
    if (scenario == "occupied") {
        spare_probe = ESP_OK;
    } else if (scenario == "probe-timeout") {
        spare_probe = ESP_ERR_TIMEOUT;
    } else {
        assert(scenario == "change-timeout");
        fail_change = true;
    }
    batch(4, ESP_OK, 4);
    assert(probes == 1 && changes == static_cast<unsigned>(fail_change) && !missed && target == 0x62);
}

int main(int argc, char** argv) {
    if (argc == 2) {
        check_nack(argv[1]);
        return 0;
    }

    for (auto step : {Fault::bus, Fault::add, Fault::allocation, Fault::start}) {
        fault = step;
        const int error = step == Fault::allocation ? ESP_FAIL :
                          step == Fault::start ? ESP_ERR_INVALID_RESPONSE : ESP_ERR_NO_MEM;
        batch(1, error, 0);
        assert(!bus && !device && !context);
    }
    fault = Fault::none;
    batch(3, ESP_OK, 3);
    for (unsigned after : {1u, 3u}) {
        unplug_at = after;
        batch(3, ESP_ERR_INVALID_RESPONSE, after);
        assert(bus && device && context);
        const auto owned = opened;
        batch(3, ESP_ERR_INVALID_RESPONSE, 0);
        assert(opened == owned && bus && device && context);
        present = true;
        batch(2, ESP_OK, 2);
    }
    // The stop fails too. Return the original CRC error to the receiver.
    corrupt_and_unplug = true;
    batch(1, ESP_ERR_INVALID_CRC, 0);
    assert(bus && device && context);
    present = true;
    batch(1, ESP_OK, 1);

    fault = Fault::remove;
    batch(1, ESP_ERR_INVALID_STATE, 1);
    assert(bus && device && !context);
    batch(1, ESP_ERR_INVALID_STATE, 0);
    fault = Fault::release;
    batch(1, ESP_ERR_INVALID_STATE, 0);
    assert(bus && !device && !context);
    fault = Fault::none;
    batch(1, ESP_OK, 1);

    present = false;
    batch(1, ESP_ERR_NOT_FOUND, 0);
    assert(!bus && !device && !context);
    present = true;
    stalled = true;
    const auto before = starts;
    const auto start = ticks;
    batch(1, ESP_ERR_TIMEOUT, 0);
    const auto elapsed = ticks - start;
    assert(starts == before + 1 && elapsed >= pdMS_TO_TICKS(12'000) && elapsed < pdMS_TO_TICKS(15'000));
    stalled = false;
    batch(1, ESP_OK, 1);
    std::printf("SCD4x sampler passed. Stop, remove, release, retry, CRC and stalled batch (%u ticks).\n", elapsed);
}
