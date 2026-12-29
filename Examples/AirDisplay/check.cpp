#include "main/gauge.hpp"

#include <bit>
#include <cassert>
#include <cstdio>
#include <iostream>
#include <string>
#include <string_view>

namespace {
using namespace air;
using namespace std::string_view_literals;

constexpr auto live = "SAMPLE boot=0123456789abcdef seq=1 ppm=612 temp_mc=21700 rh_milli=45800 age_ms=100 error=0"sv;

void check_failed_batch() {
    Snapshot data;
    data.update(parse("SAMPLE boot=0123456789abcdef seq=2 ppm=770 temp_mc=21700 rh_milli=45800 age_ms=90 error=0"), 1000);
    const auto last = data.sample;
    assert(last && last->ppm == 770 && data.state(1000) == State::live);

    // A failed batch after a successful conversion returns SAMPLE, including
    // the last value, its age and the error. All pages must show SENSOR.
    data.update(parse("SAMPLE boot=0123456789abcdef seq=2 ppm=770 temp_mc=21700 rh_milli=45800 age_ms=2090 error=263"), 3000);
    for (auto page : {Page::co2, Page::temperature, Page::humidity}) {
        const auto view = make_view(data, page, 3000);
        assert(view.state == State::sensor && view.sample == last && view.age_s == 2);
    }
    // Clearing an error alone cannot renew the sample, even if the reply
    // claims a younger age. Only a new observation gets a fresh lifetime.
    data.update(parse("SAMPLE boot=0123456789abcdef seq=2 ppm=770 temp_mc=21700 rh_milli=45800 age_ms=0 error=0"), 4000);
    assert(data.sample == last && data.age(4000) == 3090 && data.state(4000) == State::live);
    assert(data.state(12'910) == State::stale);
    data.update(parse("SAMPLE boot=0123456789abcdef seq=3 ppm=781 temp_mc=21700 rh_milli=45800 age_ms=80 error=0"), 13'000);
    assert(data.state(13'000) == State::live && data.sample->ppm == 781 && data.age(13'000) == 80);
}

void check_model() {
    for (auto malformed : {
             ""sv, "EMPTY"sv, "EMPTY error=1bad"sv, "EMPTY error=0\0"sv,
             "SAMPLE boot=1 seq=1 ppm=1 temp_mc=0 rh_milli=80000 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=0 ppm=1 temp_mc=0 rh_milli=0 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=1 ppm=65536 temp_mc=0 rh_milli=0 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=4294967296 ppm=1 temp_mc=0 rh_milli=0 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=1 ppm=2 temp_mc=-45001 rh_milli=0 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=1 ppm=2 temp_mc=3 rh_milli=100001 age_ms=0 error=0"sv,
             "SAMPLE boot=0123456789abcdef seq=1 ppm=2 temp_mc=3 rh_milli=0 age_ms=-1 error=0"sv}) {
        assert(!parse(malformed));
    }
    Snapshot data;
    assert(data.state(1) == State::setup);
    data.update(parse("EMPTY error=0"), 50);
    assert(!data.sample && data.state(50) == State::waiting);
    data.update(parse(live), 1000);
    assert(data.sample && data.sample->ppm == 612 && data.sample->rh_milli == 45'800);
    assert(data.age(1150) == 250 && data.state(12'899) == State::live);
    // Repeated responses cannot refresh a sample.
    data.update(parse(live), 12'900);
    assert(data.state(12'900) == State::stale && data.age(12'900) == 12'000);
    data.update(parse("SAMPLE boot=0123456789abcdef seq=1 ppm=9 temp_mc=21700 rh_milli=45800 age_ms=0 error=0"), 13'000);
    assert(data.state(13'000) == State::invalid && data.sample->ppm == 612);
    data.update(std::unexpected(State::offline), 13'500);
    assert(data.state(13'500) == State::offline && data.age(13'500) == 12'600);
    data.update(parse("EMPTY error=263"), 14'000);
    assert(data.state(14'000) == State::sensor && !data.sample && !data.age(14'000));
    data.update(parse("SAMPLE boot=0123456789abcdef seq=2 ppm=0 temp_mc=-100 rh_milli=0 age_ms=0 error=0"), 14'010);
    assert(data.state(14'010) == State::live && data.sample->ppm == 0 && data.sample->temp_mc == -100);
    data.update(parse(live), 14'020);
    assert(data.state(14'020) == State::invalid && data.sample->sequence == 2);
    data.update(parse("SAMPLE boot=feedfacecafebeef seq=1 ppm=812 temp_mc=21700 rh_milli=45800 age_ms=80 error=0"), 15'000);
    assert(data.state(15'000) == State::live && data.sample->ppm == 812);
    // A successful empty response is authoritative, even after a prior reading.
    data.update(parse("EMPTY error=0"), 15'500);
    assert(!data.sample && data.age(15'500) == 0 && data.state(15'500) == State::waiting);
    for (auto page : {Page::co2, Page::temperature, Page::humidity}) {
        const auto view = make_view(data, page, 15'900);
        assert(!view.sample && view.state == State::waiting && view.age_s == 0);
    }
    data.update(parse("SAMPLE boot=feedfacecafebeef seq=2 ppm=1 temp_mc=0 rh_milli=0 age_ms=18446744073709551615 error=0"), 16'000);
    assert(data.state(17'000) == State::stale && data.age(17'000) == 86'400'000);

    Dial dial;
    assert(dial.page == Page::co2);
    assert(dial.touch(true) && !dial.touch(true) && dial.page == Page::temperature);
    assert(!dial.touch(false) && dial.touch(true) && dial.page == Page::humidity);
    assert(!dial.touch(false) && dial.touch(true) && dial.page == Page::co2);
}

std::uint32_t fingerprint(const View& view) {
    std::uint32_t hash = 2166136261u;
    Strip strip;
    for (int y = 0; y < width; y += rows) {
        draw(view, y, strip);
        for (auto pixel : strip) {
            hash = (hash ^ pixel) * 16777619u;
        }
    }
    return hash;
}

// Replay a page without borrowing its pixel data from the device.
int hashes() {
    unsigned age{};
    int ppm{};
    std::string state;
    while (std::cin >> age >> ppm && std::getline(std::cin >> std::ws, state)) {
        View view{Page::co2, State::setup, {}, age};
        for (auto status : {State::waiting, State::live, State::stale, State::offline,
                            State::invalid, State::sensor}) {
            if (label(status) == state) {
                view.state = status;
            }
        }
        if (view.state == State::setup || ppm < -1 || ppm > 65'535) {
            return 1;
        }
        if (ppm >= 0) {
            view.sample = Sample{0, 1, static_cast<unsigned>(ppm), 0, 0};
        }
        std::printf("%08x\n", fingerprint(view));
    }
    return std::cin.eof() ? 0 : 1;
}

void preview() {
    const auto sample = parse(live)->sample;
    const std::array frames{
        View{Page::co2, State::live, sample, 0},
        View{Page::temperature, State::live, sample, 2},
        View{Page::humidity, State::live, sample, 4},
        View{Page::co2, State::stale, sample, 13},
        View{Page::temperature, State::offline, Sample{1,1,500,-10'300,0}, 125},
        View{Page::humidity, State::waiting, {}, 0},
    };
    std::printf("P6\n720 480\n255\n");
    for (int group = 0; group < 6; group += 3) {
        for (int top = 0; top < width; top += rows) {
            Strip strips[3];
            for (int i = 0; i < 3; ++i) {
                draw(frames[group + i], top, strips[i]);
            }
            for (int y = 0; y < rows; ++y) {
                for (const auto& strip : strips) {
                    for (int x = 0; x < width; ++x) {
                        const int dx = x - 120;
                        const int dy = y + top - 120;
                        const auto rgb = dx * dx + dy * dy <= 119 * 119 ?
                                         std::byteswap(strip[y * width + x]) : 0;
                        std::putchar(((rgb >> 11) & 31) * 255 / 31);
                        std::putchar(((rgb >> 5) & 63) * 255 / 63);
                        std::putchar((rgb & 31) * 255 / 31);
                    }
                }
            }
        }
    }
}
}  // namespace

int main(int argc, char** argv) {
    if (argc == 2 && std::string_view{argv[1]} == "--hashes") {
        return hashes();
    }
    check_model();
    check_failed_batch();
    if (argc > 1) {
        preview();
        return std::ferror(stdout) ? 1 : 0;
    }
    const auto sample = parse(live)->sample;
    // The headless firmware emits the same fingerprint. Pin preview frames
    // so a blank page, swapped byte order or changed glyphs are observable.
    constexpr std::array live_frames{0x8ab69cc9u, 0x6e6346abu, 0xd3de20b8u};
    constexpr std::array stale_frames{0xebf6623fu, 0x2abf58beu, 0x6f0712fcu};
    for (auto page : {Page::co2, Page::temperature, Page::humidity}) {
        const auto hash = fingerprint({page, State::live, sample, 0});
        const auto stale = fingerprint({page, State::stale, sample, 13});
        const auto index = static_cast<int>(page);
        assert(hash == live_frames[index] && stale == stale_frames[index]);
        std::printf("DISPLAY host page=%d live=%08x stale=%08x\n", static_cast<int>(page), hash, stale);
    }
    std::puts("Display passed. Parser, repeated IDs, source restart, age, tap and drawing.");
}
