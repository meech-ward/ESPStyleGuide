#include "main/sign.hpp"
#include "main/request.hpp"
#include "../Control/Ble/main/wire.hpp"
#include "../SocketClient/components/outbound/assembly.hpp"

#include <cassert>
#include <cstdio>

namespace {
using namespace light;
using namespace std::chrono_literals;
using enum control::Rejection;
constexpr Peer web{Source::web, 1}, ble{Source::ble, 1}, next{Source::web, 2};

void ownership(Peer first, Peer rival) {
    DeskSign sign;
    assert(!sign.connect({}) && !sign.connect({first.source, 0}));
    assert(sign.connect(first) && sign.connect(rival));
    assert(!sign.state().command && sign.state().owner == Peer{});
    assert(sign.set(first, {0, 20}, 0ms, 0ms) == std::unexpected(out_of_order));
    assert(sign.set(first, {1, -1}, 0ms, 0ms) == std::unexpected(out_of_range));
    assert(sign.set(first, {1, 101}, 0ms, 0ms) == std::unexpected(out_of_range));
    assert(sign.set(first, {1, 20}, 2ms, 1ms) == std::unexpected(expired));
    assert(sign.set(first, {1, 20}, -1ms, 0ms) == std::unexpected(expired));
    assert(sign.set(first, {1, 100}, 10ms, 10ms));
    assert(!sign.connect(first));
    assert(sign.set(first, {1, 90}, 200ms, 200ms) == std::unexpected(out_of_order));
    assert(sign.set(first, {2, 0}, 400ms, 405ms));
    sign.expire(510ms);
    assert(sign.state().owner == first && sign.state().command && !sign.state().percent());
    assert(sign.set(rival, {1, 65}, 850ms, 899ms) == std::unexpected(busy));
    assert(sign.set(first, {2, 45}, 899ms, 899ms) == std::unexpected(out_of_order));
    // The rival is judged at decision time, its own age starts at receipt.
    assert(sign.set(rival, {1, 65}, 895ms, 900ms));
    assert(sign.state().age_at_expiry == 500 && sign.state().expiries == 1);
    assert(sign.set(first, {2, 45}, 900ms, 900ms) == std::unexpected(out_of_order));
    sign.disconnect(first);
    assert(sign.state().owner == rival && sign.state().percent() == 65);
    assert(sign.set(first, {3, 40}, 1000ms, 1000ms) == std::unexpected(old_connection));
    sign.expire(1394ms);
    assert(sign.state().owner == rival);
    sign.expire(1395ms);
    assert(sign.state().owner == Peer{} && !sign.state().command && sign.state().expiries == 2);
    assert(sign.set(rival, {1, 10}, 1395ms, 1395ms) == std::unexpected(out_of_order));
    assert(sign.set(rival, {2, 99}, 1395ms, 1395ms));
    const Peer new_rival{rival.source, 2};
    assert(sign.connect(new_rival));
    assert(!sign.state().command && sign.set(new_rival, {1, 50}, 1400ms, 1400ms));
    sign.disconnect(rival);
    assert(sign.state().owner == new_rival);
    assert(sign.set(rival, {3, 90}, 1400ms, 1401ms) == std::unexpected(old_connection));
    sign.disconnect(new_rival);
    assert(!sign.state().command);
}

void fragments() {
    DeskSign sign;
    assert(sign.connect(web));
    outbound::Assembly assembly;
    auto first = assembly.append(false, false, "1 1 ", 100ms, 101ms);
    assert(first && !*first);
    auto last = assembly.append(true, true, "60", 599ms, 600ms);
    assert(last && *last && (*last)->received == 100ms);
    auto request = parse_sign((*last)->text, web.session);
    assert(request && sign.set(web, *request, (*last)->received, 600ms) == std::unexpected(expired));
    assert(sign.set(web, *request, 600ms, 600ms));
    assert(sign.connect(next));
    assert(parse_sign((*last)->text, next.session).error() == "STALE");
    for (auto text : {"", "-1 1 60", "2", "2 3", "2  1 0", "2 4294967296 9", "2 3 00 "}) {
        assert(parse_sign(text, next.session).error() == "FORMAT");
    }
    const auto largest = bench::decode(bench::encode({UINT32_MAX, 0}));
    assert(sign.connect(ble) && sign.set(ble, largest, 602ms, 602ms));
    assert(sign.set(ble, {1, 10}, 602ms, 602ms) == std::unexpected(out_of_order));
    static_assert(bench::busy == 131 && bench::field_count == 7);
}
}  // namespace

int main() {
    ownership(web, ble);
    ownership(ble, web);
    fragments();
    std::puts("Desk sign passed. Zero, renewal, exact deadline, fragments, retry, takeover and old sessions.");
}
