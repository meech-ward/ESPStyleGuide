#include "grants.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <expected>
#include <optional>
#include <source_location>

namespace {
using namespace std::chrono_literals;
using namespace grants;
using light::Source;
using enum Role;

void check(const auto& result, std::source_location where = std::source_location::current()) {
    if (!result) {
        std::fprintf(stderr, "Grant check failed at line %u\n", static_cast<unsigned>(where.line()));
        std::exit(1);
    }
}

auto refused(auto reason) {
    return std::unexpected(Failure{reason});
}

void permissions(Source first, Source second) {
    Panel panel;
    check(panel.open(first, std::nullopt) == std::unexpected(Denied::unverified));
    check(panel.open(first, 1) == std::unexpected(Denied::not_enrolled));
    check(panel.open(first, 0) == std::unexpected(Denied::unverified));
    check(!panel.enroll(0, controller));
    check(panel.enroll(1, controller));
    check(panel.enroll(2, viewer));
    check(!panel.enroll(2, controller));
    check(panel.enroll(3, controller));
    check(!panel.enroll(4, viewer));
    check(panel.open(Source::idle, 1) == std::unexpected(Denied::invalid_source));

    const auto owner = panel.open(first, 1);
    check(owner);
    check(panel.read(*owner) == 0);
    check(panel.write(*owner, {1, 70}, 10ms, 20ms));
    check(panel.open(first, 2) == std::unexpected(Denied::slot_busy));
    const auto observer = panel.open(second, 2);
    check(observer);
    check(panel.read(*observer) == 70);
    check(panel.write(*observer, {1, 0}, 30ms, 30ms) == refused(Denied::read_only));
    check(panel.read(*owner) == 70);
    panel.close(*observer);
    check(panel.read(*observer) == std::unexpected(Denied::stale));

    const auto rival = panel.open(second, 3);
    check(rival);
    check(panel.write(*rival, {1, 60}, 509ms, 509ms) == refused(control::Rejection::busy));
    check(panel.read(*rival) == 70);
    // The lease expires at receipt + 500 ms. A refused write consumed no sequence.
    check(panel.write(*rival, {1, 60}, 509ms, 510ms));
    panel.close(*owner);
    panel.close(*observer);
    check(panel.write(*observer, {2, 5}, 511ms, 511ms) == refused(Denied::stale));
    check(panel.write(*rival, {1, 5}, 512ms, 512ms) == refused(control::Rejection::out_of_order));
    panel.tick(1008ms);
    check(panel.read(*rival) == 60);
    panel.tick(1009ms);
    check(panel.read(*rival) == 0);
}

void replacement(Source first, Source second) {
    Panel panel;
    check(panel.enroll(1, controller));
    const auto owner = panel.open(first, 1);
    const auto other = panel.open(second, 1);
    check(owner && other);
    check(panel.write(*owner, {1, 80}, 0ms, 0ms));
    panel.revoke(1);
    check(panel.read(*owner) == std::unexpected(Denied::stale));
    check(panel.read(*other) == std::unexpected(Denied::stale));
    check(panel.open(first, 1) == std::unexpected(Denied::not_enrolled));

    check(panel.enroll(1, viewer));
    check(panel.enroll(2, controller));
    const auto observer = panel.open(first, 1);
    const auto next = panel.open(second, 2);
    check(observer && next);
    check(panel.read(*observer) == 0);
    check(panel.write(*observer, {1, 50}, 1ms, 1ms) == refused(Denied::read_only));
    check(panel.write(*next, {1, 35}, 2ms, 2ms));
    panel.close(*other);
    check(panel.write(*owner, {2, 80}, 3ms, 3ms) == refused(Denied::stale));
    check(panel.read(*observer) == 35);
    panel.revoke(1);
    check(panel.read(*next) == 35);
    // The timer can be late. Even a refused write must expire an old command.
    check(panel.write(*owner, {3, 80}, 502ms, 502ms) == refused(Denied::stale));
    check(panel.read(*next) == 0);
}
}  // namespace

int main() {
    permissions(Source::ble, Source::web);
    permissions(Source::web, Source::ble);
    replacement(Source::ble, Source::web);
    replacement(Source::web, Source::ble);
    std::puts("Both transports passed grant, expiry, revocation and replacement checks.");
}
