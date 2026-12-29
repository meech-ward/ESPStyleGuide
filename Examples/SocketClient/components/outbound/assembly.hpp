#pragma once

#include "outbound.hpp"

#include <algorithm>
#include <array>
#include <expected>
#include <optional>

namespace outbound {
using Time = std::chrono::milliseconds;

struct Message {
    std::string_view text;
    Time received;
};

// The transport supplies whole frames. A text message can span several
// frames and an unrelated control frame can arrive between them.
class Assembly {
public:
    [[nodiscard]] bool expired(Time now) const {
        return active_ && now - first_ >= limit;
    }

    // An empty optional needs another fragment. An error ends this session.
    // A completed view is valid until the next append.
    [[nodiscard]] std::expected<std::optional<Message>, const char*>
    append(bool continuation, bool final, std::string_view bytes, Time arrival, Time now) {
        if (continuation != active_) {
            return std::unexpected("order");
        }
        if (!active_) {
            first_ = arrival;
            used_ = 0;
        }
        if (now - first_ >= limit) {
            return std::unexpected("incomplete");
        }
        if (bytes.size() > buffer_.size() - used_) {
            return std::unexpected("size");
        }
        for (const char c : bytes) {
            if (c < ' ' || c > '~') {
                return std::unexpected("alphabet");
            }
            buffer_[used_++] = c;
        }
        active_ = !final;
        if (!final) {
            return std::nullopt;
        }
        if (!used_) {
            return std::unexpected("empty");
        }
        return Message{{buffer_.data(), used_}, first_};
    }

private:
    static constexpr Time limit{2000};
    std::array<char, capacity> buffer_;
    Time first_{};
    std::size_t used_{};
    bool active_{};
};

class Backoff {
public:
    void exchanged() { next_ = 250; }
    [[nodiscard]] unsigned take() {
        const auto delay = next_;
        next_ = std::min(next_ * 2, 4000u);
        return delay;
    }
private:
    unsigned next_{250};
};
}  // namespace outbound
