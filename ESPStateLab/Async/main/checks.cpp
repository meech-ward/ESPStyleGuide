#include "checks.hpp"
#include "retry.hpp"

#include <array>
#include <cstdio>
#include <cstdlib>

namespace retry {

Stats frames;
static bool refuse{};

void* allocate_frame(std::size_t bytes) noexcept {
    if (refuse) {
        return nullptr;
    }
    auto* frame = std::malloc(bytes);
    if (frame) {
        frames.bytes = bytes;
        ++frames.allocated;
        const auto live = frames.allocated - frames.freed;
        if (live > frames.peak) {
            frames.peak = live;
        }
    }
    return frame;
}

void release_frame(void* frame) noexcept {
    std::free(frame);
    ++frames.freed;
}

// Keep checks active with NDEBUG on the devices.
#define CHECK(...) do { if (!(__VA_ARGS__)) { \
    std::printf("FAIL line=%d %s\n", __LINE__, #__VA_ARGS__); return false; \
} } while (false)

template<class Workflow>
bool check_transitions() {
    constexpr std::array requests{
        Action{1, Step::connect, 1}, Action{1, Step::wait, 1, 250},
        Action{1, Step::connect, 2}, Action{1, Step::wait, 2, 500},
        Action{1, Step::connect, 3},
    };
    constexpr Action restart{2, Step::connect, 1};

    for (std::size_t stop = 0; stop < requests.size(); ++stop) {
        Workflow job;
        CHECK(!job.complete({}, true));
        CHECK(job.start(1) == requests.front());
        for (std::size_t index = 0; index < stop; ++index) {
            CHECK(job.complete(requests[index], false) == requests[index + 1]);
            CHECK(!job.complete(requests[index], true));
        }
        job.cancel();
        job.cancel();
        CHECK(frames.allocated == frames.freed);
        CHECK(!job.complete(requests[stop], true));
        CHECK(job.start(2) == restart);
        CHECK(!job.complete(requests[stop], true));
        CHECK(job.complete(restart, true) == Action{2, Step::ready, 1});
        CHECK(frames.allocated == frames.freed);
    }

    for (unsigned success = 1; success <= 4; ++success) {
        Workflow job;
        CHECK(job.start(1) == requests.front());
        for (std::size_t index = 0; index < requests.size(); ++index) {
            const auto request = requests[index];
            if (request.step == Step::connect && request.attempt == success) {
                CHECK(job.complete(request, true) == Action{1, Step::ready, request.attempt});
                CHECK(!job.complete(request, true));
                break;
            }
            const auto next = index + 1 < requests.size() ? requests[index + 1]
                                                          : Action{1, Step::exhausted, 3};
            CHECK(job.complete(request, false) == next);
        }
        CHECK(!job.complete(requests.back(), true));
        CHECK(frames.allocated == frames.freed);
    }

    Workflow job;
    const auto old = job.start(1);
    CHECK(job.start(2) == restart);
    CHECK(!job.complete(old, true));
    CHECK(job.complete(restart, false) == Action{2, Step::wait, 1, 250});
    return true;  // Destroy with a timer outstanding.
}

bool check_lifetimes() {
    CHECK(check_transitions<Direct>());
    CHECK(frames.allocated == 0);
    CHECK(check_transitions<Suspended>());
    CHECK(frames.allocated == 16 && frames.freed == 16 && frames.peak == 1);

    Suspended job;
    const auto old = job.start(1);
    refuse = true;
    const auto failed = job.start(2);
    refuse = false;
    CHECK(failed == Action{2, Step::no_memory});
    CHECK(!job.complete(old, true));
    CHECK(frames.allocated == frames.freed);
    const auto next = job.start(3);
    CHECK(job.complete(next, true) == Action{3, Step::ready, 1});
    CHECK(frames.allocated == 18 && frames.freed == 18 && frames.peak == 1);
    return true;
}

}  // namespace retry

#ifndef ESP_PLATFORM
int main() {
    if (!retry::check_lifetimes()) {
        return 1;
    }
    const auto& stats = retry::frames;
    std::printf("Retry PASS direct=%zu suspended=%zu frame=%zu allocations=%u frees=%u peak=%u\n",
                sizeof(retry::Direct), sizeof(retry::Suspended), stats.bytes,
                stats.allocated, stats.freed, stats.peak);
}
#endif
