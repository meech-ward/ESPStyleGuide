#pragma once

#include "model.hpp"

#include <expected>
#include <limits>
#include <mutex>

namespace room {

using Lookup = std::expected<std::optional<std::uint16_t>, int>;
struct SaveFailure {
    int code;
    bool may_have_written;
};
using Save = std::expected<void, SaveFailure>;

// The device and the local simulator exercise the same service. Only the
// store knows how to establish a fresh read after an interrupted write.
class Store {
public:
    [[nodiscard]] virtual Lookup restore() = 0;
    [[nodiscard]] virtual Save write(std::uint16_t ppm) = 0;
protected:
    ~Store() = default;
};

class Service {
public:
    Service(std::uint64_t boot, Store& store) : store_(store) {
        state_.boot = boot;
        const auto saved = store.restore();
        if (!saved) {
            state_.storage_error = saved.error();
            state_.uncertain = true;
            return;
        }
        state_.limit = saved->value_or(1000);
        state_.from_default = !saved->has_value();
    }

    [[nodiscard]] Snapshot snapshot() const {
        const std::lock_guard lock{mutex_};
        return state_;
    }

    // One sampler. A sequence is allocated before the first lossy handoff.
    // Return that conversion and the policy that evaluated it together.
    // A later snapshot may already reflect an edit from the other radio.
    [[nodiscard]] Snapshot record(std::uint64_t time_ms, std::uint16_t ppm, int temp_mc, unsigned rh_milli) {
        const std::lock_guard lock{mutex_};
        const auto next = state_.reading ? state_.reading->sequence + 1u : 1u;
        if (state_.reading && state_.reading->stale(time_ms)) {
            state_.streak = 0;
        }
        state_.awaiting_sample = false;
        state_.reading = Reading{next, time_ms, ppm, temp_mc, rh_milli};
        state_.sensor_error = 0;
        if (!state_.limit || !*state_.limit || ppm < *state_.limit) {
            state_.streak = 0;
        } else if (state_.streak < 2) {
            ++state_.streak;
        }
        return state_;
    }

    void fault(int error) {
        const std::lock_guard lock{mutex_};
        state_.sensor_error = error;
        state_.streak = 0;
    }

    // Both transports return the result of this request. A concurrent reader
    // can still observe a newer request in the next snapshot.
    [[nodiscard]] Outcome edit(std::uint64_t boot, std::uint32_t revision, std::uint16_t ppm) {
        const std::unique_lock writer{writer_, std::try_to_lock};
        if (!writer) {
            return Outcome::busy;  // Never entered the ordered stream of edits.
        }
        {
            const std::lock_guard lock{mutex_};
            if (!valid_limit(ppm)) {
                return state_.latest = Outcome::rejected;
            }
            if (boot != state_.boot || revision != state_.revision ||
                revision == std::numeric_limits<std::uint32_t>::max()) {
                return state_.latest = Outcome::conflict;
            }
        }

        // No state lock over flash. A conversion or fault may arrive here.
        const auto saved = store_.write(ppm);
        const std::lock_guard lock{mutex_};
        if (!saved) {
            state_.storage_error = saved.error().code;
            if (!saved.error().may_have_written) {
                return state_.latest = Outcome::failed;
            }
            state_.uncertain = true;
            ++state_.revision;
            return state_.latest = Outcome::uncertain;
        }
        if (state_.limit != ppm) {
            state_.awaiting_sample = ppm != 0 && state_.reading.has_value();
            state_.streak = 0;
        }
        ++state_.revision;
        state_.limit = ppm;
        state_.storage_error = 0;
        state_.from_default = false;
        state_.uncertain = false;
        return state_.latest = Outcome::saved;
    }

private:
    Store& store_;
    mutable std::mutex mutex_;
    std::mutex writer_;
    Snapshot state_{};
};

}  // namespace room
