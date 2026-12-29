#include "../../Examples/Control/Wifi/main/history.hpp"

#include <cstdio>

namespace {

using History = history::History<2>;
constexpr int read_failed = 7;  // Synthetic fault, independent of any driver.

[[nodiscard]] history::Reading reading(unsigned seconds, unsigned ppm) {
    return {.time_ms = seconds * 1000ULL, .ppm = ppm, .temp_mc = 22000, .rh_milli = 45000};
}

[[nodiscard]] bool slow_recorder(History& history) {
    if (!history.begin(4)) {
        return false;
    }
    history.offer(reading(5, 600));
    history.offer(reading(10, 600));
    history.offer(reading(15, 640));
    history.finish(read_failed);  // Fourth request produced no reading.

    const auto screen = history.latest();
    const auto batch = history.progress();
    if (!screen.item || screen.item->sequence != 3 || screen.item->reading.ppm != 640 ||
        screen.error != read_failed || batch.requested != 4 || batch.offered != 3 ||
        batch.pending != 2 || batch.dropped != 1) {
        return false;
    }

    // Acknowledging what the screen saw would skip earlier observations.
    if (history.acknowledge(screen.item->sequence)) {
        return false;
    }
    for (unsigned sequence = 1; sequence <= 2; ++sequence) {
        const auto next = history.front();
        if (!next || next->sequence != sequence || next->reading.ppm != 600 ||
            !history.acknowledge(sequence)) {
            return false;
        }
    }
    return !history.front();
}

[[nodiscard]] bool retry_after_fault(History& history) {
    if (!history.begin(1)) {
        return false;
    }
    const auto waiting = history.latest();
    if (!waiting.item || waiting.item->sequence != 3 || waiting.item->reading.time_ms != 15000 ||
        waiting.error != read_failed || history.progress().error != 0) {
        return false;
    }

    history.offer(reading(25, 620));
    history.finish(0);
    const auto recovered = history.latest();
    return recovered.item && recovered.item->sequence == 4 && recovered.item->reading.ppm == 620 &&
           recovered.error == 0 && history.acknowledge(4);
}

}  // namespace

int main() {
    History history;
    if (!slow_recorder(history)) {
        std::puts("The screen and recorder lost their independent delivery guarantees.");
        return 1;
    }
    if (!retry_after_fault(history)) {
        std::puts("The fault should remain visible until a new reading arrives.");
        return 1;
    }
    std::puts("Screen saw #3, recorder kept #1 and #2. Reading #4 cleared the fault.");
}
