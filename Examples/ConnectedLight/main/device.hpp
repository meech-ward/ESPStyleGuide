#pragma once

#include <sdkconfig.h>
#include "state.hpp"

#if CONFIG_LIGHT_EXPERIMENT
#include "timing.hpp"
#endif

#if CONFIG_LIGHT_DESK_SIGN
#include "sign.hpp"
#else
#include "light.hpp"
#endif

namespace light {
#if CONFIG_LIGHT_DESK_SIGN
using Controller = DeskSign;
using State = CommandState<Claim>;
#else
using Controller = Light;
#endif

struct Observation {
    State state;
    bool lit;
};

[[nodiscard]] Time now();
[[nodiscard]] bool connect(Peer peer);
void disconnect(Peer peer);
[[nodiscard]] std::expected<void, control::Rejection> set(Peer peer, control::Request input, Time received);
[[nodiscard]] Observation observe();
void initialize_output();
void tick();
void offline();
#if CONFIG_LIGHT_EXPERIMENT
[[nodiscard]] Timing counters();
#endif
void start_ble(const char* name);
}  // namespace light
