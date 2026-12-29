#pragma once

#include <brightness.hpp>

#include <array>
#include <optional>

namespace display {

class Backlight {
public:
    [[nodiscard]] Result set(Edit edit) { return apply(current_, edit); }
    [[nodiscard]] Snapshot read() const { return current_; }

private:
    Snapshot current_;
};

struct Request {
    std::uint32_t id;
    Edit edit;
};

struct Completion {
    std::uint32_t id;
    Result result;
};

// One event loop. Neither method runs concurrently with the other.
class Inbox {
public:
    [[nodiscard]] bool offer(Request request) {
        if (count_ == waiting_.size()) {
            return false;
        }
        waiting_[(first_ + count_) % waiting_.size()] = request;
        ++count_;
        return true;
    }

    [[nodiscard]] std::optional<Completion> step(auto set) {
        if (!count_) {
            return std::nullopt;
        }
        const auto request = waiting_[first_];
        first_ = (first_ + 1) % waiting_.size();
        --count_;
        return Completion{request.id, set(request.edit)};
    }

private:
    std::array<Request, 2> waiting_{};
    unsigned first_{};
    unsigned count_{};
};

class BacklightService {
public:
    [[nodiscard]] bool offer(Request request) { return edits_.offer(request); }
    [[nodiscard]] std::optional<Completion> step() {
        return edits_.step([this](Edit edit) { return light_.set(edit); });
    }
    [[nodiscard]] Snapshot read() const { return light_.read(); }

private:
    Inbox edits_;
    Backlight light_;
};

}  // namespace display
