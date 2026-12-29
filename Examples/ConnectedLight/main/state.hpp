#pragma once

#include "../../Control/control.hpp"

#include <optional>

namespace light {
using control::Time;

enum class Source { idle, web, ble };

struct Peer {
    Source source;
    unsigned session;
    bool operator==(const Peer&) const = default;
};

template<class Command>
struct CommandState {
    Peer owner{};
    std::optional<Command> command;
    [[nodiscard]] int percent() const { return command ? command->percent : 0; }
    unsigned expiries{};
    unsigned age_at_expiry{};
    unsigned drops{};
    unsigned cutoffs{};
};

// One GATT slot. Only commit a new session if the application accepted it.
class Link {
public:
    [[nodiscard]] Peer candidate() const { return {Source::ble, session_ + 1}; }
    [[nodiscard]] Peer peer() const { return {Source::ble, session_}; }
    [[nodiscard]] bool active() const { return handle_.has_value(); }
    [[nodiscard]] bool matches(std::uint16_t handle) const { return handle_ == handle; }

    [[nodiscard]] bool open(std::uint16_t handle, auto accept) {
        if (active() || !accept(candidate())) {
            return false;
        }
        ++session_;
        handle_ = handle;
        return true;
    }

    void close(auto leave) {
        if (active()) {
            handle_.reset();
            leave(peer());
        }
    }

private:
    unsigned session_{};
    std::optional<std::uint16_t> handle_;
};
}  // namespace light
