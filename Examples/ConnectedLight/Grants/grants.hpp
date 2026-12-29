#pragma once

#include "../main/sign.hpp"

#include <array>
#include <cstdint>
#include <expected>
#include <limits>
#include <optional>
#include <variant>

namespace grants {

// Local identifiers supplied by a trusted adapter. Never take these values
// from the command. A Peer is a callback token scoped to this Panel's lifetime.
using Device = std::uint32_t;
enum class Role { viewer, controller };
enum class Denied { unverified, not_enrolled, read_only, invalid_source, slot_busy, stale, exhausted };
using Failure = std::variant<Denied, control::Rejection>;

class Panel {
public:
    [[nodiscard]] bool enroll(Device id, Role role) {
        if (!id || lookup(id) || (role != Role::viewer && role != Role::controller)) {
            return false;
        }
        for (auto& grant : grants_) {
            if (!grant.id) {
                grant = {id, role};
                return true;
            }
        }
        return false;
    }

    void revoke(Device id) {
        if (!id) {
            return;
        }
        for (auto& grant : grants_) {
            if (grant.id == id) {
                grant = {};
            }
        }
        for (auto& link : links_) {
            if (link.id == id) {
                close(link.peer);
            }
        }
    }

    [[nodiscard]] std::expected<light::Peer, Denied> open(
        light::Source source, std::optional<Device> verified) {
        if (!verified || !*verified) {
            return std::unexpected(Denied::unverified);
        }
        if (!lookup(*verified)) {
            return std::unexpected(Denied::not_enrolled);
        }
        auto* link = slot(source);
        if (!link) {
            return std::unexpected(Denied::invalid_source);
        }
        if (link->id) {
            return std::unexpected(Denied::slot_busy);
        }
        if (generation_ == std::numeric_limits<unsigned>::max()) {
            return std::unexpected(Denied::exhausted);
        }
        const light::Peer peer{source, generation_ + 1};
        if (!sign_.connect(peer)) {
            return std::unexpected(Denied::slot_busy);
        }
        ++generation_;
        *link = {*verified, peer};
        return peer;
    }

    void close(light::Peer peer) {
        auto* link = slot(peer.source);
        if (link && link->peer == peer) {
            sign_.disconnect(peer);
            *link = {};
        }
    }

    [[nodiscard]] std::expected<int, Denied> read(light::Peer peer) const {
        if (!current_role(peer)) {
            return std::unexpected(Denied::stale);
        }
        return sign_.state().percent();
    }

    [[nodiscard]] std::expected<void, Failure> write(
        light::Peer peer, control::Request request, light::Time received, light::Time now) {
        sign_.expire(now);
        const auto role = current_role(peer);
        if (!role) {
            return std::unexpected(Denied::stale);
        }
        if (*role != Role::controller) {
            return std::unexpected(Denied::read_only);
        }
        // Keep the original deadline, ordering and contention decisions.
        return sign_.set(peer, request, received, now);
    }

    void tick(light::Time now) { sign_.expire(now); }

private:
    struct Grant { Device id{}; Role role{}; };
    struct Link { Device id{}; light::Peer peer{}; };

    [[nodiscard]] std::optional<Role> lookup(Device id) const {
        for (const auto& grant : grants_) {
            if (id && grant.id == id) {
                return grant.role;
            }
        }
        return std::nullopt;
    }

    [[nodiscard]] std::optional<Role> current_role(light::Peer peer) const {
        for (const auto& link : links_) {
            if (link.id && link.peer == peer) {
                return lookup(link.id);
            }
        }
        return std::nullopt;
    }

    Link* slot(light::Source source) {
        switch (source) {
            case light::Source::web: return &links_[0];
            case light::Source::ble: return &links_[1];
            default: return nullptr;
        }
    }

    std::array<Grant, 3> grants_{};
    std::array<Link, 2> links_{};
    unsigned generation_{};
    light::DeskSign sign_;
};
}  // namespace grants
