#include "air_ble_observer.hpp"
#include <cassert>
#include <cstdio>

namespace {
// Called after the initial WATCH, before the simulated worker can drain
// another event. HELLO leaves the connection state unchanged.
void fill_queue() {
    assert(!bench::try_command("WATCH 0123abcz"));
    for (unsigned i = 0; i < 12; ++i) {
        assert(bench::try_command("HELLO"));
    }
    assert(!bench::try_command("STOP"));
    assert(!bench::try_command("WATCH 0123abcd"));
}
}  // namespace

// Linked into AirBle's existing central simulation. The sequence advances
// on a successful read even if a notification went missing.
void bench::observe(unsigned subscriptions, unsigned notifications, unsigned sequence,
                    unsigned drops, unsigned) {
    static unsigned calls{};
    if (++calls == 1) {
        fill_queue();
    } else if (calls == 2) {
        assert(try_command("HELLO"));  // One slot available again.
        assert(!try_command("STOP"));
        std::puts("Observed full queue and retry");
    }
    static bool received{};
    static bool recovered{};
    if (sequence == 11 && notifications > 0) received = true;
    if (received && sequence == 12) recovered = true;
    if (recovered && sequence == 0 && subscriptions == 2 && notifications == 9 && drops == 6) {
        std::puts("Observed notification, resync and stop");
    }
}
