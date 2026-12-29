#include "deadline.hpp"

#include <iostream>

using namespace sampling;
using namespace std::chrono_literals;
using std::chrono::microseconds;

constexpr auto simulate(microseconds until_due, microseconds advance, bool success = true) {
    Instant time{10s};
    const auto sleep = [&](microseconds) {
        time += advance;
        return success;
    };
    return wait_for_slot(time + until_due, [&] { return time; }, sleep);
}

static_assert(simulate(0us, 0us, false));
static_assert(simulate(1ms, 1ms));
static_assert(simulate(1ms, 2999us));
static_assert(simulate(1ms, 3ms) == std::unexpected(Miss::too_late));
static_assert(simulate(999us, 1ms) == std::unexpected(Miss::too_short));
static_assert(simulate(1ms, 1ms, false) == std::unexpected(Miss::sleep_failed));
static_assert(simulate(6ms, 4ms) == std::unexpected(Miss::too_late));
static_assert(simulate(10ms, 4ms) == std::unexpected(Miss::still_early));
static_assert(simulate(10ms, 0us) == std::unexpected(Miss::still_early));

int main() {
    unsigned ready{}, retried{}, skipped{};
    long long requested, elapsed, uptime;
    while (std::cin >> requested >> elapsed >> uptime) {
        const Instant woke{microseconds{uptime}};
        auto time = woke - microseconds{elapsed};
        const auto due = time + microseconds{requested};
        unsigned calls{};
        const auto sleep = [&](microseconds delay) {
            ++calls;
            if (calls == 1 && delay == microseconds{requested}) {
                time = woke;  // Recorded first return.
                return true;
            }
            if (calls == 2 && delay == due - woke) {
                time += delay;  // Simulated retry hits its target exactly.
                return true;
            }
            return false;
        };

        const auto result = wait_for_slot(due, [&] { return time; }, sleep);
        if (result && calls == 1 && time >= due && time - due < 2ms) {
            ++ready;
        } else if (result && calls == 2 && time == due && due - woke >= 1ms) {
            ++retried;
        } else if (result == std::unexpected(Miss::too_short) && calls == 1 &&
                   woke < due && due - woke < 1ms) {
            ++skipped;
        } else {
            return 1;
        }
    }
    std::cout << "Recorded wakes in window " << ready << ", simulated retries " << retried
              << ", skipped short waits " << skipped << '\n';
    return std::cin.eof() && ready == 6 && retried == 2 && skipped == 4 ? 0 : 1;
}
