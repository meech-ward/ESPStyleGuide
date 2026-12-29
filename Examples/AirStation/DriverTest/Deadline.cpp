#include <air_reading.hpp>

#include <cassert>
#include <cstdio>

namespace {
unsigned calls;
unsigned valid_on;
int64_t read_us;
esp_err_t otherwise;

void prepare(unsigned ready, int64_t duration = 0, esp_err_t pending = ESP_ERR_NOT_FINISHED) {
    calls = 0;
    ticks = 0;
    valid_on = ready;
    read_us = duration;
    otherwise = pending;
}
}  // namespace

int64_t esp_timer_get_time() {
    return static_cast<int64_t>(ticks) * 1'000'000 / configTICK_RATE_HZ + calls * read_us;
}

extern "C" esp_err_t scd4x_read_measurement(scd4x_t*, scd4x_measurement_t* value) {
    value->co2 = 600;
    return ++calls == valid_on ? ESP_OK : otherwise;
}

int main() {
    scd4x_t sensor{};
    prepare(3);
    const auto first = air::next_reading(sensor);
    assert(first && first->co2 == 600 && calls == 3 && esp_timer_get_time() == 500'000);
    prepare(0, 0, ESP_ERR_INVALID_CRC);
    assert(air::next_reading(sensor).error() == ESP_ERR_INVALID_CRC && calls == 1);
    prepare(0);
    assert(air::next_reading(sensor).error() == ESP_ERR_TIMEOUT && calls == 48);
    prepare(1, 12'000'000);
    assert(air::next_reading(sensor).error() == ESP_ERR_TIMEOUT);
    prepare(1, 11'999'999);
    assert(air::next_reading(sensor).has_value());
    std::puts("SCD4x reader passed. Pending, CRC, stalled conversion and deadline boundary.");
}
