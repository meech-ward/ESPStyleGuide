#pragma once

#include <array>
#include <cstdint>
#include <limits>
#include <optional>

namespace history {

struct Reading {
    std::uint64_t time_ms;
    unsigned ppm;
    int temp_mc;
    int rh_milli;
};

struct Sample {
    Reading reading;
    unsigned sequence;
};

// Both transports copy one coherent observation. The newest batch can be
// running while the sensor still has a fault and an older good reading.
struct Latest {
    std::optional<Sample> item;
    int error;
};

// The producer issues a sequence before deciding whether the FIFO has room.
// The display and the recorder have deliberately different loss policies.
template<unsigned Capacity>
class History {
    static_assert(Capacity > 0);
public:
    struct Progress {
        unsigned first;
        unsigned requested;
        unsigned offered;
        unsigned pending;
        unsigned dropped;
        bool running;
        int error;
    };

    [[nodiscard]] bool begin(unsigned count) {
        if (progress_.running || progress_.pending || !count || count > 10'000 ||
            count > std::numeric_limits<unsigned>::max() - next_) {
            return false;
        }
        progress_ = {next_, count, 0, 0, 0, true, 0};
        return true;
    }

    void offer(Reading reading) {
        ++progress_.offered;
        fault_ = 0;
        latest_ = Sample{reading, next_++};
        if (progress_.pending == queue_.size()) {
            ++progress_.dropped;
            return;
        }
        queue_[(head_ + progress_.pending) % queue_.size()] = *latest_;
        ++progress_.pending;
    }

    void finish(int error) {
        if (error) {
            fault_ = error;
        }
        progress_.error = error;
        progress_.running = false;
    }

    [[nodiscard]] std::optional<Sample> front() const {
        if (progress_.pending == 0) {
            return {};
        }
        return queue_[head_];
    }

    [[nodiscard]] bool acknowledge(unsigned sequence) {
        if (progress_.pending == 0 || queue_[head_].sequence != sequence) {
            return false;
        }
        head_ = (head_ + 1) % queue_.size();
        --progress_.pending;
        return true;
    }

    [[nodiscard]] Progress progress() const { return progress_; }
    [[nodiscard]] Latest latest() const { return {latest_, fault_}; }

private:
    Progress progress_{};
    unsigned next_{1};
    std::optional<Sample> latest_;
    std::array<Sample, Capacity> queue_{};
    unsigned head_{};
    int fault_{};
};

}  // namespace history
