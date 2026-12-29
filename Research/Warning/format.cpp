#include "protocol.hpp"

#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <span>

namespace {
using room::protocol::format_snapshot_json;

void measure(const char* name, const room::Snapshot& snap, std::uint64_t now) {
    std::array<char, 512> reference{};
    const auto size = format_snapshot_json(snap, now, reference);
    assert(size && *size > 0);
    std::array<char, 512> dest;
    for (const auto capacity : {std::size_t{0}, *size - 1, *size, std::size_t{JSON_CAPACITY}}) {
        dest.fill('#');
        const auto result = format_snapshot_json(snap, now, std::span{dest}.first(capacity));
        if (capacity < *size) {
            assert(!result && result.error() == room::protocol::FormatError::buffer_too_small);
        } else {
            assert(result == size && std::equal(reference.begin(), reference.begin() + *size, dest.begin()));
        }
        assert(std::all_of(dest.begin() + capacity, dest.end(), [](char c) { return c == '#'; }));
    }
    std::printf("%-17s %3zu / %d bytes   spare %d\n", name, *size, JSON_CAPACITY,
                JSON_CAPACITY - static_cast<int>(*size));
}
}

int main() {
    using namespace room;
    Snapshot snap;
    measure("boot", snap, 0);
    snap.last_reading = Reading{.time_ms = 5000, .co2_ppm = 1120};
    snap.revision = 1;
    snap.sensor_status = SensorStatus::ok;
#ifdef TWO_READINGS
    snap.high_streak = 1;
    snap.sample_sequence = 1;
#endif
    measure("first-high", snap, 5200);
    snap.sensor_status = SensorStatus::fault;
    snap.sensor_error = 264;
    snap.sensor_retrying = true;
    measure("retry", snap, 10500);

    // Stress the encoder's field widths independently of application reachability.
    snap.revision = UINT32_MAX;
#ifdef TWO_READINGS
    snap.high_streak = 2;
    snap.sample_sequence = UINT32_MAX;
#endif
    snap.last_reading->co2_ppm = UINT16_MAX;
    snap.sensor_error = std::numeric_limits<int>::min();
    snap.sensor_retrying = false;
    snap.threshold = {ThresholdStatus::commit_uncertain, UINT16_MAX, std::numeric_limits<int>::min(), UINT16_MAX};
    snap.sensor_status = SensorStatus::waiting;
    snap.last_reading->time_ms = UINT64_MAX;
    measure("wide-age-zero", snap, UINT64_MAX);
    snap.last_reading->time_ms = 10'000'000'000'000'000'000ULL;
    measure("wide-split", snap, UINT64_MAX);
    // esp_timer_get_time() is signed microseconds. The real code divides by 1000.
    constexpr auto clock_limit = static_cast<std::uint64_t>(INT64_MAX) / 1000;
    snap.last_reading->time_ms = clock_limit / 2;
    measure("clock-split", snap, clock_limit);
}
