#include <recording/recorder.hpp>

#include <array>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <type_traits>

namespace {

using recording::Item;
using recording::Reading;
using recording::Recorder;
using recording::Status;

static_assert(std::is_default_constructible_v<Recorder<2>>);
static_assert(!std::is_copy_constructible_v<Recorder<2>>);
static_assert(!std::is_copy_assignable_v<Recorder<2>>);

// Generate every eight-step history with two input values (including zero),
// poll and finish. The reference keeps a deque instead of a circular array.
template<std::size_t Capacity>
void check_histories() {
    constexpr unsigned steps = 8;
    constexpr unsigned histories = 1U << (2 * steps);
    for (unsigned code = 0; code < histories; ++code) {
        Recorder<Capacity> recorder;
        std::deque<Reading> accepted;
        auto idle = Status::waiting;

        const auto check_poll = [&] {
            Item expected = idle;
            if (!accepted.empty()) {
                expected = accepted.front();
                accepted.pop_front();
            }
            if (recorder.poll() != expected) {
                std::fprintf(stderr, "Mismatch at capacity %zu, history %u\n", Capacity, code);
                std::exit(EXIT_FAILURE);
            }
        };

        for (unsigned step = 0; step < steps; ++step) {
            const auto action = (code >> (step * 2)) & 3U;
            if (action == 2) {
                check_poll();
            } else if (action == 3) {
                recorder.finish();
                if (idle == Status::waiting) idle = Status::finished;
            } else {
                const Reading reading{static_cast<std::uint16_t>(action)};
                recorder.offer(reading);
                if (idle != Status::waiting) continue;
                if (accepted.size() == Capacity) idle = Status::overflow;
                else accepted.push_back(reading);
            }
        }
        while (!accepted.empty()) check_poll();
        check_poll();
        check_poll();
    }
    std::printf("Capacity %zu passed %u histories.\n", Capacity, histories);
}

}  // namespace

int main() {
    check_histories<1>();
    check_histories<2>();
    check_histories<3>();
}
