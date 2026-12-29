#pragma once

#include "state.hpp"

namespace light {
struct Claim {
    static constexpr Time lifetime{500};
    Time received;
    int percent;

    [[nodiscard]] bool valid_at(Time now) const {
        return received >= Time::zero() && now >= received && now - received < lifetime;
    }
};

// A connection can stay open for many claims. Only the first accepted
// write claims the sign. A level of zero holds it dark for the same time.
class DeskSign {
public:
    [[nodiscard]] bool connect(Peer peer) {
        if (peer.source == Source::idle || !peer.session) {
            return false;
        }
        auto& slot = session(peer.source);
        if (slot.id == peer.session) {
            return false;
        }
        if (slot.id) {
            disconnect({peer.source, slot.id});
        }
        slot = {peer.session, 0};
        return true;
    }

    void disconnect(Peer peer) {
        if (peer.source == Source::idle || !peer.session || session(peer.source).id != peer.session) {
            return;
        }
        session(peer.source) = {};
        if (peer.source == Source::ble) {
            ++state_.drops;
            state_.cutoffs += peer == state_.owner && state_.percent() != 0;
        }
        if (peer == state_.owner) {
            clear();
        }
    }

    [[nodiscard]] std::expected<void, control::Rejection> set(
        Peer peer, control::Request request, Time received, Time now) {
        using enum control::Rejection;
        expire(now);
        if (peer.source == Source::idle || !peer.session || peer.session != session(peer.source).id) {
            return std::unexpected(old_connection);
        }
        auto& slot = session(peer.source);
        if (request.sequence <= slot.last) {
            return std::unexpected(out_of_order);
        }
        if (request.percent < 0 || request.percent > 100) {
            return std::unexpected(out_of_range);
        }
        const Claim claim{received, request.percent};
        if (!claim.valid_at(now)) {
            return std::unexpected(expired);
        }
        if (state_.command && state_.owner != peer) {
            return std::unexpected(busy);
        }
        slot.last = request.sequence;
        state_.owner = peer;
        state_.command = claim;
        return {};
    }

    void expire(Time now) {
        if (state_.command && !state_.command->valid_at(now)) {
            state_.age_at_expiry = static_cast<unsigned>((now - state_.command->received).count());
            ++state_.expiries;
            clear();
        }
    }

    [[nodiscard]] CommandState<Claim> state() const { return state_; }

private:
    struct Session { unsigned id{}, last{}; };
    Session web_, ble_;
    CommandState<Claim> state_;

    Session& session(Source source) { return source == Source::web ? web_ : ble_; }

    void clear() {
        state_.owner = {};
        state_.command.reset();
    }
};
}  // namespace light
