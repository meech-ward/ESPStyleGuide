#include "control.hpp"
#include "Ble/main/wire.hpp"

#include <cstdio>
#include <type_traits>

namespace {
using namespace std::chrono_literals;
using control::Command;
using control::Control;
using control::Rejection;

static_assert(std::is_trivially_copyable_v<Command>);

static_assert(bench::encode({0x12345678, -25}) == bench::Write{0x78, 0x56, 0x34, 0x12, 75});
static_assert(bench::decode(bench::encode({UINT32_MAX, 100})).sequence == UINT32_MAX);

[[nodiscard]] bool long_session() {
    Control dial;
    const auto connection = dial.connect();
    for (unsigned i = 1; i <= 1000; ++i) {
        const control::Time start{i * 100};
        const auto input = bench::decode(bench::encode({i, -25}));
        const auto applied = dial.request(connection, input, start, start);
        if (!applied || input.sequence != i || applied->at(start + 249ms) != -25 ||
            applied->at(start + 250ms) != 0) {
            return false;
        }
        if (i == 256 && dial.request(connection, {1, 0}, start, start) !=
                            std::unexpected(Rejection::out_of_order)) {
            return false;
        }
    }
    return true;
}

[[nodiscard]] bool exercise() {
    Control dial;
    const auto first = dial.connect();
    const auto applied = dial.request(first, {2, 60}, 10ms, 30ms);
    if (!applied || applied->at(30ms) != 60 || applied->at(9ms) != 0) {
        return false;
    }
    // Rejected commands cannot replace the value or extend its lifetime.
    if (dial.request(first, {2, 70}, 50ms, 60ms) != std::unexpected(Rejection::out_of_order) ||
        dial.request(first, {1, 40}, 60ms, 70ms) != std::unexpected(Rejection::out_of_order) ||
        dial.request(first, {3, 110}, 80ms, 90ms) != std::unexpected(Rejection::out_of_range) ||
        applied->at(259ms) != 60 || applied->at(260ms) != 0) {
        return false;
    }
    if (dial.request(first, {4, 10}, 100ms, 350ms) != std::unexpected(Rejection::expired) ||
        dial.request(first, {4, 10}, 350ms, 349ms) != std::unexpected(Rejection::expired)) {
        return false;
    }
    const auto reverse = dial.request(first, {4, -25}, 360ms, 609ms);
    if (!reverse || reverse->at(609ms) != -25 || reverse->at(610ms) != 0 ||
        !dial.disconnect(first) || dial.disconnect(first) ||
        dial.request(first, {6, 80}, 620ms, 621ms) != std::unexpected(Rejection::disconnected)) {
        return false;
    }
    const auto second = dial.connect();
    const auto next = dial.request(second, {1, 50}, 630ms, 640ms);
    if (!next || dial.disconnect(first) || next->at(650ms) != 50 ||
        dial.request(first, {7, 90}, 645ms, 650ms) != std::unexpected(Rejection::old_connection)) {
        return false;
    }
    const auto zero = dial.request(second, {2, 0}, 660ms, 661ms);
    return zero && zero->at(661ms) == 0;
}
}  // namespace

int main() {
    if (!exercise() || !long_session()) {
        std::fputs("Control model failed.\n", stderr);
        return 1;
    }
    std::puts("Control passed. Ordering, range, deadlines, disconnect, reconnect and zero.");
}
