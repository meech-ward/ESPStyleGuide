#include <recording/recorder.hpp>
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <variant>

namespace {

using recording::Reading;
using recording::Status;
constexpr unsigned capacity = 128;
constexpr unsigned burst = 96;
constexpr unsigned rounds = 256;
constexpr unsigned samples = burst * rounds;
constexpr unsigned trials = 12;
using Lab = recording::Recorder<capacity>;

// As in round 5, every status is outside the range of a 16-bit reading.
constexpr unsigned code(Status status) {
    return 65536u + static_cast<unsigned>(status);
}

unsigned poll(Lab& ring) {
    const auto item = ring.poll();
    if (const auto* reading = std::get_if<Reading>(&item)) {
        return reading->millivolts;
    }
    return code(std::get<Status>(item));
}

// Same fixed ring, terminal states and prefix retention as the round 5 control.
struct Plain {
    std::uint16_t slots[capacity]{};
    unsigned head = 0;
    unsigned size = 0;
    Status empty = Status::waiting;

    void offer(Reading reading) {
        if (empty != Status::waiting) {
            return;
        }
        if (size == capacity) {
            empty = Status::overflow;
            return;
        }
        slots[(head + size) % capacity] = reading.millivolts;
        ++size;
    }

    void finish() {
        if (empty == Status::waiting) {
            empty = Status::finished;
        }
    }
};

unsigned poll(Plain& ring) {
    if (ring.size == 0) {
        return code(ring.empty);
    }
    const auto value = ring.slots[ring.head];
    ring.head = (ring.head + 1) % capacity;
    --ring.size;
    return value;
}

template<class Ring>
bool check_end(bool overflow) {
    Ring ring;
    if (poll(ring) != code(Status::waiting)) {
        return false;
    }
    for (unsigned i = 0; i < capacity; ++i) {
        ring.offer({static_cast<std::uint16_t>(i / 2)});
    }
    if (overflow) {
        ring.offer({999});
    }
    ring.finish();
    for (unsigned i = 0; i < capacity; ++i) {
        if (poll(ring) != i / 2) {
            return false;
        }
    }
    ring.offer({42});
    const auto end = code(overflow ? Status::overflow : Status::finished);
    return poll(ring) == end && poll(ring) == end;
}

struct Run {
    std::int64_t us;
    std::uint32_t digest;
    bool valid;
};

// Build the expected sequence directly, with no ring or burst boundaries.
std::uint32_t reference(unsigned start) {
    std::uint32_t digest = 2166136261u;
    for (unsigned i = 0; i < samples; ++i) {
        digest = (digest ^ ((start + i) & 0xffffu)) * 16777619u;
    }
    return digest;
}

template<class Ring>
[[gnu::noinline]] Run measure(std::uint16_t start) {
    Ring ring;
    auto sent = start;
    auto expected = start;
    unsigned mismatch = 0;
    std::uint32_t digest = 2166136261u;
    asm volatile("" : : "r"(&ring) : "memory");  // Initialize before the clock starts.
    const auto begin = esp_timer_get_time();
    for (unsigned i = 0; i < rounds; ++i) {
        for (unsigned n = 0; n < burst; ++n) {
            ring.offer({sent++});
        }
        // Make each full burst visible to the compiler before reading it back.
        asm volatile("" : : "r"(&ring) : "memory");
        for (unsigned n = 0; n < burst; ++n) {
            const auto value = poll(ring);
            mismatch |= value ^ expected++;
            digest = (digest ^ value) * 16777619u;
        }
    }
    asm volatile("" : : "r"(&ring), "r"(digest), "r"(mismatch) : "memory");
    const auto elapsed = esp_timer_get_time() - begin;
    ring.finish();
    return {elapsed, digest, mismatch == 0 && poll(ring) == code(Status::finished)};
}

}  // namespace

bool check_recorder() {
    if (!check_end<Lab>(false) || !check_end<Plain>(false) ||
        !check_end<Lab>(true) || !check_end<Plain>(true)) {
        std::puts("RING_FAIL stage=terminal");
        return false;
    }

    struct Pair { Run plain, lab; };
    std::array<Pair, trials + 1> runs{};  // Trial zero warms both paths.
    for (unsigned trial = 0; trial <= trials; ++trial) {
        vTaskDelay(1);
        const auto start = static_cast<std::uint16_t>(60000u + trial * 257u);
        auto& [plain, lab] = runs[trial];
        if (trial % 2 == 1) {
            plain = measure<Plain>(start);
            lab = measure<Lab>(start);
        } else {
            lab = measure<Lab>(start);
            plain = measure<Plain>(start);
        }
        const auto wanted = reference(start);
        if (!plain.valid || !lab.valid || plain.us <= 0 || lab.us <= 0 ||
            plain.digest != wanted || lab.digest != wanted) {
            std::printf("RING_FAIL stage=batch trial=%u\n", trial);
            return false;
        }
    }

    for (unsigned trial = 1; trial <= trials; ++trial) {
        const auto& [plain, lab] = runs[trial];
        std::printf("RING trial=%u first=%s rounds=%u samples=%u plain_us=%" PRId64
                    " lab_us=%" PRId64 " digest=%" PRIu32 "\n",
                    trial, trial % 2 ? "plain" : "lab", rounds, samples,
                    plain.us, lab.us, lab.digest);
    }
    return true;
}
