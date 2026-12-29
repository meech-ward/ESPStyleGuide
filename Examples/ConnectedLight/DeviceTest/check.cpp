#include "../main/device.hpp"
#include <outbound.hpp>

#include <driver/gpio.h>
#include <esp_timer.h>

#include <cassert>
#include <cstdio>

namespace {
using namespace light;
using namespace std::chrono_literals;
using enum control::Rejection;
constexpr Peer web{Source::web, 1}, replacement{Source::web, 2}, ble{Source::ble, 1};
unsigned network_session = web.session;

void verify_link() {
    Link link;
    auto accept = [](Peer p) { return p.session == 1; };
    assert(link.open(10, accept));
    assert(!link.open(11, [](Peer) { return true; }));
    assert(link.matches(10) && !link.matches(11) && link.peer() == ble);
    int releases{};
    auto leave = [&](Peer p) { assert(p == ble); ++releases; };
    link.close(leave);
    link.close(leave);
    assert(!link.active() && releases == 1);
    assert(!link.open(12, accept));
    assert(link.peer() == ble);
    assert(link.open(13, [](Peer p) { return p.session == 2; }));
}

void exercise() {
    initialize_output();
    clock_us = 1'000'000;
    assert(!connect(replacement));  // A callback from another network generation.
    assert(connect(web));
    assert(set(web, {1, 80}, 1000ms));
    network_session = 0;
    assert(set(web, {2, 0}, 1000ms) == std::unexpected(old_connection));
    assert(observe().lit);
    network_session = 1;
#if CONFIG_LIGHT_DESK_SIGN
    constexpr auto deadline = 1500ms;
#else
    constexpr auto deadline = 1250ms;
#endif
    clock_us = deadline.count() * 1000 - 1;
    tick();
    assert(observe().lit);
    clock_us += 2001;
    const auto n = clock_reads;
    assert(set(web, {2, 60}, deadline + 2ms));
    // One decision clock sample. The diagnostic build separately times both edges.
    assert(clock_reads - n == (CONFIG_LIGHT_EXPERIMENT ? 3u : 1u));
    assert((writes == std::vector<int>{1, 0, 1, 0}));
    assert(observe().state.expiries == 1 && observe().lit);
    assert(connect(ble));
#if CONFIG_LIGHT_DESK_SIGN
    assert(set(ble, {1, 0}, deadline) == std::unexpected(busy));
    assert(observe().lit);
    clock_us += 500'000;
    tick();
    assert(set(ble, {1, 0}, deadline + 502ms));
    assert(!observe().lit && observe().state.command && observe().state.owner == ble);
    assert(set(web, {3, 90}, deadline + 502ms) == std::unexpected(busy));
    assert(set(ble, {1, 85}, deadline + 502ms) == std::unexpected(out_of_order));
    clock_us += 499'999;
    assert(set(ble, {2, -1}, deadline + 600ms) == std::unexpected(out_of_range));
    assert(observe().state.owner == ble);
    ++clock_us;
    assert(set(web, {3, 90}, deadline + 1002ms));
    disconnect(ble);
    assert(observe().state.owner == web && observe().lit);
    assert(set(ble, {3, 0}, deadline + 1002ms) == std::unexpected(old_connection));
    assert(observe().lit);
    network_session = 2;
    assert(connect(replacement));
    assert(!observe().lit && !observe().state.command);
    assert(set(replacement, {1, 70}, deadline + 1002ms));
    disconnect(web);
    assert(observe().lit);
    offline();
    assert(!observe().lit);
#else
    assert(!observe().lit && !observe().state.command);
    assert(!connect(replacement));
    assert(set(ble, {1, 70}, deadline + 2ms));
    offline();
    assert(observe().lit);
    disconnect(ble);
    assert(!observe().lit && observe().state.cutoffs == 1);
    assert(set(web, {3, 40}, deadline + 2ms) == std::unexpected(old_connection));
    network_session = 2;
    assert(connect(replacement));
    const auto before = writes.size();
    assert(set(replacement, {1, 0}, deadline + 2ms));
    clock_us += 250'000;
    tick();
    assert(writes.size() == before && observe().state.expiries == 2);
    assert(set(replacement, {2, 1}, deadline + 2ms) == std::unexpected(expired));
    assert(!observe().lit);
    assert(set(replacement, {2, 1}, deadline + 252ms));
    offline();
    assert(!observe().lit);
#if CONFIG_LIGHT_EXPERIMENT
    const auto stats = counters();
    assert(stats.edges == writes.size()-1 && stats.expired_on == 1 && stats.expired_zero == 1);
    assert(stats.web_cutoffs == 1 && stats.longest_on == 252'000);

    Timing window;
    window.tick(1);
    window.tick(100'001);
    window.edge(true, 140'000);
    window.tick(145'000);
    window.tick(150'001);
    window.edge(false, 150'500);
    window.tick(220'000);
    window.edge(true, 230'000);
    window.tick(270'000);
    assert(window.max_tick == 100'000 && window.max_lit_tick == 5'001);
    window.accepted(ble, 1, 1'000);
    window.accepted(ble, 2, 120'000);
    window.accepted(ble, 3, 200'000);
    window.accepted({Source::ble, 2}, 1, 500'000);
    assert(window.max_gap == 119'000 && window.gap_at == 2);
#endif
#endif
    assert(!locked);
}
}  // namespace

bool outbound::current(unsigned session) noexcept {
    assert(locked);
    return session != 0 && session == network_session;
}

int main() {
    verify_link();
    exercise();
    std::puts("Controller passed. Conflicting BLE handles, single decision time, pin writes and session loss.");
}
