#pragma once

#include "storage.hpp"

namespace offline {

// One owner. Reads return a copy so releasing the head cannot invalidate a sender.
template<std::uint32_t Slots>
class Ram {
    static_assert(Slots > 0);
    std::array<Sample, Slots> slots_{};
    std::uint32_t head_{}, count_{};

public:
    [[nodiscard]] Status open() { return {}; }
    [[nodiscard]] std::uint32_t size() const { return count_; }
    [[nodiscard]] std::uint32_t capacity() const { return Slots; }
    [[nodiscard]] Metrics metrics() const { return {}; }

    [[nodiscard]] Status append(const Sample& reading) {
        if (!valid(reading)) {
            return std::unexpected(Error::invalid);
        }
        if (count_ == Slots) {
            return std::unexpected(Error::full);
        }
        slots_[(head_ + count_) % Slots] = reading;
        ++count_;
        return {};
    }

    [[nodiscard]] Next oldest() const {
        if (!count_) {
            return std::nullopt;
        }
        return slots_[head_];
    }

    [[nodiscard]] Status acknowledge(Id id) {
        if (!count_ || slots_[head_].id() != id) {
            return std::unexpected(Error::stale);
        }
        head_ = (head_ + 1) % Slots;
        --count_;
        return {};
    }
};

}  // namespace offline
