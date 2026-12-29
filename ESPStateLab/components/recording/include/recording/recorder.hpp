#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <variant>

namespace recording {

struct Reading {
    std::uint16_t millivolts;

    constexpr bool operator==(const Reading&) const = default;
};

enum class Status { waiting, finished, overflow };
using Item = std::variant<Reading, Status>;

// One owner calls all three operations in order. No concurrent access.
// Each recorder gets only the readings the owner offers to it.
template<std::size_t Capacity>
class Recorder {
    static_assert(Capacity > 0);

public:
    constexpr Recorder() = default;
    Recorder(const Recorder&) = delete;
    Recorder& operator=(const Recorder&) = delete;

    // The first refusal ends this segment. poll() reports the loss after the
    // accepted prefix. Later offers have no effect, even after space opens.
    constexpr void offer(Reading reading) {
        if (when_empty_ != Status::waiting) {
            return;
        }
        if (size_ == Capacity) {
            when_empty_ = Status::overflow;
            return;
        }
        slots_[(head_ + size_) % Capacity] = reading;
        ++size_;
    }

    constexpr void finish() {
        if (when_empty_ == Status::waiting) {
            when_empty_ = Status::finished;
        }
    }

    // A terminal status repeats. Only waiting can be followed by a reading.
    [[nodiscard]] constexpr Item poll() {
        if (size_ == 0) {
            return when_empty_;
        }
        const auto reading = slots_[head_];
        head_ = (head_ + 1) % Capacity;
        --size_;
        return reading;
    }

private:
    std::array<Reading, Capacity> slots_{};
    std::size_t head_ = 0;
    std::size_t size_ = 0;
    Status when_empty_ = Status::waiting;
};

}  // namespace recording
