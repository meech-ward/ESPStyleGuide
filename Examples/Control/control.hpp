#pragma once

#include <chrono>
#include <cstdint>
#include <expected>

namespace control {
using Time = std::chrono::milliseconds;

struct Request {
    std::uint32_t sequence;
    int percent;
};

enum class Rejection { disconnected, old_connection, out_of_order, out_of_range, expired, busy };

// Receipt is local monotonic time. Both the caller and the output task use
// this same interval. Keeping the origin also lets us report actual expiry age.
// This dial has one sequence floor per active connection, a signed range
// and 250 ms lifetime. A different policy can reuse Request and Time alone.
struct Command {
    static constexpr Time lifetime{250};
    Time received{};
    int percent{};

    [[nodiscard]] constexpr bool valid_at(Time now) const {
        return received >= Time::zero() && now >= received && now - received < lifetime;
    }

    [[nodiscard]] constexpr int at(Time now) const {
        return valid_at(now) ? percent : 0;
    }
};

// One transport owner validates commands. The output task holds the returned
// value and clears it when the current connection ends or changes.
class Control {
public:
    [[nodiscard]] unsigned connect() {
        active_ = true;
        last_sequence_ = 0;
        return ++generation_;
    }

    bool disconnect(unsigned connection) {
        if (!active_ || connection != generation_) {
            return false;
        }
        active_ = false;
        return true;
    }

    [[nodiscard]] std::expected<Command, Rejection> request(unsigned connection, Request input,
                                                            Time received, Time now) {
        if (!active_) {
            return std::unexpected(Rejection::disconnected);
        }
        if (connection != generation_) {
            return std::unexpected(Rejection::old_connection);
        }
        if (input.sequence <= last_sequence_) {
            return std::unexpected(Rejection::out_of_order);
        }
        if (input.percent < -100 || input.percent > 100) {
            return std::unexpected(Rejection::out_of_range);
        }
        const Command command{received, input.percent};
        if (!command.valid_at(now)) {
            return std::unexpected(Rejection::expired);
        }
        last_sequence_ = input.sequence;
        return command;
    }

private:
    unsigned generation_{};
    bool active_{};
    std::uint32_t last_sequence_{};
};

}  // namespace control
