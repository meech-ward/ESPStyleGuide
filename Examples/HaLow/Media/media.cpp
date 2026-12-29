#include "media.hpp"
#include "radio.h"
#include "stream.hpp"
#include "udp.hpp"

#include <driver/usb_serial_jtag.h>
#include <esp_heap_caps.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <span>

#ifndef CONFIG_HALOW_AP_MODE
#include "capture.hpp"
#endif

namespace {
#ifdef CONFIG_HALOW_AP_MODE
// The optional bench recorder runs in the same task as receive(). Size it
// for the largest supported run. No flash writes or USB output during a run.
constexpr std::size_t capacity = 500 * (640 + 3) + 250 * (16384 + 3);
// Keep the optional timestamps in the same PSRAM allocation as the received
// data. Print them only after validating the entire transaction.
struct ArrivalTimes {
    std::array<std::uint32_t, 500> audio;
    std::array<std::uint32_t, 250> video;

    static void print(const char* track, std::span<const std::uint32_t> times) {
        std::printf("MEDIA %s_us=", track);
        for (std::size_t i = 0; i < times.size(); ++i) {
            std::printf("%s%" PRIu32, i ? "," : "", times[i]);
        }
        std::puts("");
    }
};

struct Recorder {
    ArrivalTimes* times{};
    unsigned frames{};
    std::uint8_t* data{};
    std::size_t used{};
    bool enabled{};
    std::int64_t first{};
    std::array<unsigned, 4> late{};

    void append(bool video, std::uint32_t seq, std::span<const std::uint8_t> payload) {
        const auto now = esp_timer_get_time();
        if (!video) {
            if (!seq) {
                first = now;
            }
            const auto lag = now - first - seq * 20'000LL;
            for (unsigned i = 0; i < late.size(); ++i) {
                late[i] += lag > (50'000LL << i);
            }
        }
        if (!enabled) {
            return;
        }
        if (payload.size() + 3 > capacity - used) {
            enabled = false;
            return;
        }
        if (video) {
            times->video[seq] = now - first;
            ++frames;
        } else {
            times->audio[seq] = now - first;
        }
        data[used++] = video ? 'V' : 'A';
        data[used++] = payload.size() >> 8;
        data[used++] = payload.size() & 255;
        std::memcpy(data + used, payload.data(), payload.size());
        used += payload.size();
    }

    // USB is deliberately outside the measured interval. Each write gets a
    // short timeout and the entire export has a separate deadline.
    bool dump() const {
        const auto until = esp_timer_get_time() + 30'000'000;
        std::size_t sent = 0;
        while (sent < used && esp_timer_get_time() < until) {
            const auto n = usb_serial_jtag_write_bytes(data + sent, std::min<std::size_t>(used - sent, 1024),
                                                       pdMS_TO_TICKS(500));
            if (n <= 0) {
                break;
            }
            sent += n;
        }
        return sent == used;
    }
};
Recorder recorder;
#endif

void status(int error) {
    constexpr auto internal = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
    std::printf("MEDIA status=%d stack=%u free=%zu low=%zu psram=%zu\n", error,
                unsigned(uxTaskGetStackHighWaterMark(nullptr)), heap_caps_get_free_size(internal),
                heap_caps_get_minimum_free_size(internal), heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
}

void datagrams(char command) {
    // The USB runner boots both boards into a fresh network, then issues
    // exactly one command per board per trial. Restart both after a failure.
    static std::uint32_t sequence{};
    const auto run = ++sequence;
#ifdef CONFIG_HALOW_AP_MODE
    std::printf("MEDIA listen=%c\n", command);
    const auto result = datagram::receive(radio_address(), run);
#else
    capture::begin_period();
    const auto pacing = command == 'V' ? datagram::Pacing::spread : datagram::Pacing::consecutive;
    std::printf("MEDIA pacing=%c\n", command);
    const auto result = datagram::send(BENCH_AP_ADDRESS, run, pacing);
    capture::report();
#endif
    status(result.error);
}

void trial(char command) {
    if (command == 'U' || command == 'V') {
        datagrams(command);
        return;
    }
#ifdef CONFIG_HALOW_AP_MODE
    if (command != 'R' && command != 'L') {
        return;
    }
    recorder = {};
    if (command == 'R') {
        recorder.times = static_cast<ArrivalTimes*>(
            heap_caps_malloc(sizeof(ArrivalTimes) + capacity, MALLOC_CAP_SPIRAM));
        if (!recorder.times) {
            std::puts("LINK stopped recorder=memory");
            return;
        }
        recorder.data = reinterpret_cast<std::uint8_t*>(recorder.times + 1);
        recorder.enabled = true;
    }
    std::printf("MEDIA listen=%c\n", command);
    const auto result = stream::receive(radio_address());
    const auto& late = recorder.late;
    std::printf("MEDIA late50=%u late100=%u late200=%u late400=%u\n", late[0], late[1], late[2], late[3]);
    if (!result.error && recorder.enabled) {
        ArrivalTimes::print("audio", recorder.times->audio);
        ArrivalTimes::print("video", std::span{recorder.times->video}.first(recorder.frames));
        std::printf("MEDIA export=%zu\n", recorder.used);
        std::fflush(stdout);
        if (!recorder.dump()) {
            std::puts("LINK stopped export=timeout");
        }
    }
    heap_caps_free(recorder.times);
    recorder = {};
#else
    static auto writes = stream::Writes::split;
    if (command == 'S' || command == 'N' || command == 'J' || command == 'F') {
        writes = static_cast<stream::Writes>(command);
        return;
    }
    unsigned fps{};
    switch (command) {
        case '1': fps = 1; break;
        case '2': fps = 2; break;
        case '5': fps = 5; break;
        case 'A': fps = 10; break;
        case 'B': fps = 25; break;
        default: return;
    }
    std::printf("MEDIA writes=%c\n", static_cast<char>(writes));
    capture::begin_period();
    const auto result = stream::send(BENCH_AP_ADDRESS, esp_random(), fps, 30000, 42224, writes);
    capture::report();
#endif
    status(result.error);
}
}  // namespace

#ifdef CONFIG_HALOW_AP_MODE
void stream::observe(std::uint32_t, bool video, std::uint32_t seq, std::span<const std::uint8_t> bytes) {
    recorder.append(video, seq, bytes);
}
#endif

void media::run() {
#ifndef CONFIG_HALOW_AP_MODE
    if (const auto error = capture::start(); error != ESP_OK) {
        std::printf("LINK stopped capture=%d\n", error);
        return;
    }
#endif
    bool connected{};
    for (;;) {
        const bool up = radio_ready();
        if (up != connected) {
            connected = up;
            std::printf("LINK up=%d ms=%lld\n", up, static_cast<long long>(esp_timer_get_time() / 1000));
            if (up) {
                std::printf("WIFI ip=%s\n", radio_address());
            }
        }
        char command{};
        if (usb_serial_jtag_read_bytes(&command, 1, pdMS_TO_TICKS(100)) == 1 && up) {
            trial(command);
        }
    }
}
