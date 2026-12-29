#include "main/wire.hpp"
#include "../AirDisplay/main/reading.hpp"

#include <cassert>
#include <cstdio>

using air::Report;
using air::Sample;
using air::State;
using bench::decode;
using bench::encode;

namespace {
constexpr Sample first{0x12345678, 1, 500, -45'000, 100'000};
constexpr bench::Packet example{0x78, 0x56, 0x34, 0x12, 1, 0, 0, 0, 0xf4, 1,
                                0, 0, 0, 0xa0, 0x86, 1, 0xe8, 3, 0, 0};
static_assert(encode(Report{first, 1000, 0}) == example);
static_assert(decode(example)->sample == first);

void formats() {
    for (std::size_t n = 0; n < example.size(); ++n) {
        assert(!decode(std::span{example}.first(n)));
    }
    assert(!decode(std::array<std::uint8_t, 21>{}));
    for (const auto index : {4, 12, 15}) {
        auto damaged = example;
        damaged[index] = index == 4 ? 0 : 255;
        assert(!decode(damaged));
    }
    for (auto code : {-1, 0, 263, 0x103}) {
        const auto empty = decode(encode(Report{{}, 0, code}));
        assert(empty && !empty->sample && empty->error == code);
        const Sample last{UINT32_MAX, UINT32_MAX, 65535, 130'000, 0};
        const auto parsed = decode(encode(Report{last, UINT64_MAX, code}));
        assert(parsed && parsed->sample == last && parsed->error == code && parsed->age_ms == 65535);
    }
    auto oversized = first;
    oversized.boot += 1ULL << 32;
    assert(!decode(encode({oversized, 0, 0})));
}

// Identical observations through the text adapter and the 20-byte adapter.
void consumers() {
    air::Snapshot http, ble;
    auto both = [&](std::string_view text, Report report, unsigned now, State state) {
        http.update(air::parse(text), now);
        ble.update(decode(encode(report)), now);
        assert(http.state(now) == state && ble.state(now) == state);
        assert(http.sample == ble.sample && http.age(now) == ble.age(now));
    };
    both("EMPTY error=0", {{}, 0, 0}, 0, State::waiting);
    both("SAMPLE boot=0000000012345678 seq=1 ppm=500 temp_mc=-45000 rh_milli=100000 age_ms=1000 error=0",
         {first, 1000, 0}, 0, State::live);
    http.update(std::unexpected(State::offline), 5000);
    ble.update(std::unexpected(State::offline), 5000);
    assert(http.sample == first && ble.sample == first && ble.state(6000) == State::offline);
    both("SAMPLE boot=0000000012345678 seq=1 ppm=500 temp_mc=-45000 rh_milli=100000 age_ms=0 error=0",
         {first, 0, 0}, 10'999, State::live);
    assert(ble.state(11'000) == State::stale && http.state(11'000) == State::stale);
    both("SAMPLE boot=0000000012345678 seq=1 ppm=500 temp_mc=-45000 rh_milli=100000 age_ms=12100 error=263",
         {first, 12'100, 263}, 11'100, State::sensor);
    assert(ble.sample == first);
    auto changed = first;
    ++changed.ppm;
    both("SAMPLE boot=0000000012345678 seq=1 ppm=501 temp_mc=-45000 rh_milli=100000 age_ms=0 error=0",
         {changed, 0, 0}, 12'000, State::invalid);
    assert(ble.sample == first);
    ++changed.boot;
    both("SAMPLE boot=0000000012345679 seq=1 ppm=501 temp_mc=-45000 rh_milli=100000 age_ms=0 error=0",
         {changed, 0, 0}, 12'001, State::live);
    assert(ble.sample == changed);
    both("EMPTY error=263", {{}, 0, 263}, 12'005, State::sensor);
    assert(!ble.sample && !http.sample && !http.age(12'005));
    both("EMPTY error=0", {}, 12'010, State::waiting);
    assert(!ble.sample);

    // The sensor advertises only the low 32 bits of its full HTTP boot token.
    const auto wide = air::parse("SAMPLE boot=abcdabcd12345678 seq=1 ppm=500 temp_mc=-45000 "
                                 "rh_milli=100000 age_ms=1000 error=0");
    const auto narrow = decode(example);
    assert(wide && wide->sample && narrow && narrow->sample && wide->sample != narrow->sample);
    auto mapped = *wide->sample;
    mapped.boot = static_cast<std::uint32_t>(mapped.boot);
    assert(mapped == narrow->sample);
}
}  // namespace

int main() {
    formats();
    consumers();
    std::puts("AirBle passed. Wire bounds, HTTP and BLE freshness, offline, duplicate, reset and error.");
}
