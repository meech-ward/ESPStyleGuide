#pragma once

#include "state.hpp"

namespace light {
using State = CommandState<control::Command>;

// A local BLE connection takes priority. Its departure leaves the light idle.
// A displaced WebSocket needs a new connection to acquire control again.
class Light {
public:
    [[nodiscard]] bool connect(Peer peer) {
        if (peer.source == Source::idle || state_.owner.source == Source::ble) {
            return false;
        }
        state_.command.reset();
        state_.owner = peer;
        generation_ = control_.connect();
        return true;
    }

    void disconnect(Peer peer) {
        if (peer != state_.owner || !control_.disconnect(generation_)) {
            return;
        }
        if (peer.source == Source::ble) {
            ++state_.drops;
            state_.cutoffs += state_.percent() != 0;
        }
        state_.command.reset();
        state_.owner = {};
    }

    [[nodiscard]] std::expected<void, control::Rejection> set(
        Peer peer, control::Request input, Time received, Time now) {
        if (peer != state_.owner) {
            return std::unexpected(control::Rejection::old_connection);
        }
        const auto result = control_.request(generation_, input, received, now);
        if (!result) {
            return std::unexpected(result.error());
        }
        state_.command = *result;
        return {};
    }

    void expire(Time now) {
        if (state_.command && !state_.command->valid_at(now)) {
            state_.age_at_expiry = static_cast<unsigned>((now - state_.command->received).count());
            ++state_.expiries;
            state_.command.reset();
        }
    }

    [[nodiscard]] State state() const { return state_; }

private:
    control::Control control_;
    unsigned generation_{};
    State state_;
};
}  // namespace light
