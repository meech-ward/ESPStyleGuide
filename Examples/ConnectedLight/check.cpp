#include "main/light.hpp"
#include "../Control/Ble/main/wire.hpp"
#include "../Control/Wifi/main/commands.hpp"

#include <cassert>
#include <cstdio>

int main() {
    using namespace light;
    using namespace std::chrono_literals;
    using enum control::Rejection;
    constexpr Peer web{Source::web, 1}, local{Source::ble, 1}, next{Source::web, 2};
    Light light;
    assert(light.connect(web));
    const auto request = control::parse_request("1 75");
    assert(request && light.set(web, *request, 1ms, 250ms));
    light.expire(250ms);
    assert(light.state().percent() == 75);
    light.expire(251ms);
    assert(!light.state().command && light.state().expiries == 1);
    assert(light.set(web, *request, 251ms, 251ms) == std::unexpected(out_of_order));
    assert(light.set(web, {2, 10}, 0ms, 251ms) == std::unexpected(expired));
    assert(light.set(web, {2, 60}, 251ms, 251ms));
    assert(light.connect(local) && !light.state().command);
    assert(!light.connect(next));
    const auto setting = bench::decode(bench::encode({1, -20}));
    assert(light.set(local, setting, 252ms, 253ms));
    assert(light.set(web, {3, 0}, 251ms, 254ms) == std::unexpected(old_connection));
    light.disconnect(web);
    assert(light.state().percent() == -20);
    light.disconnect(local);
    assert(!light.state().command && light.state().cutoffs == 1);
    assert(light.set(web, {4, 100}, 255ms, 255ms) == std::unexpected(old_connection));
    assert(light.connect(next));
    assert(light.set(next, {1, 101}, 260ms, 260ms) == std::unexpected(out_of_range));
    assert(light.set(next, {1, 0}, 261ms, 261ms));
    light.disconnect(local);
    assert(light.state().command && !light.state().percent());
    light.disconnect(next);
    assert(!light.state().command && light.state().owner.source == Source::idle);
    std::puts("Light passed. Handoff, late disconnect, displaced peer, expiry and explicit zero.");
}
