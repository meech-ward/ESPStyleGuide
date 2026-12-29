#pragma once

// Portable state of one classroom monitor. No SDK headers: the firmware and
// the host checks compile this same file.

#include <cmath>
#include <cstdint>
#include <expected>
#include <optional>

namespace room {

using Millis = std::int64_t;  // Monotonic time since boot. No wall clock offline.
using Status = int;           // An esp_err_t value. Zero is never stored as a failure.

struct Measurement {
    std::uint32_t sequence;  // Assigned here, once per successful reading.
    std::uint16_t ppm;
    Millis at;  // Acquisition time. Retries and later faults never change it.
};

// A fault outstanding since the last good reading. Starting a retry keeps it.
struct Fault {
    Status status;  // Most recent failure.
    Millis since;   // First failure after the last good reading.
    std::uint32_t failures;
    bool retrying;
};

enum class Origin : std::uint8_t { defaulted, saved };

// A known threshold, or the storage status that prevented knowing it.
struct Setting {
    std::uint16_t ppm;  // Zero turns the warning off.
    Origin origin;
    constexpr bool operator==(const Setting&) const = default;
};
using Threshold = std::expected<Setting, Status>;

// What happened to the most recent change request. Kept in RAM only.
enum class Outcome : std::uint8_t { none, saved, rejected, not_saved, uncertain };
struct LastChange {
    Outcome outcome;
    std::uint16_t requested;  // Saturated for display when out of range.
    Status error;             // Storage status for not_saved and uncertain.
};

// pending: the latest healthy reading is at or above the threshold, but fewer
// than two consecutive fresh conversions have been.
enum class Warning : std::uint8_t { off, clear, raised, unavailable, pending };

// Consecutive fresh conversions at or above the threshold that applied when
// each was recorded. Saturates: only "at least two" matters.
inline constexpr std::uint8_t confirming = 2;

struct Snapshot {
    std::optional<Measurement> reading;
    std::optional<Fault> fault;
    Threshold threshold;
    LastChange change;
    std::uint32_t version;  // Increments on every change.
    bool persistence_uncertain;
    std::uint8_t streak;    // Advanced only by Room::record, never by a read.
};

// One decision for every reader: HTTP, WebSocket and BLE. Reading a snapshot
// any number of times cannot change it.
[[nodiscard]] constexpr Warning warning(const Snapshot& s) {
    if (s.threshold && s.threshold->ppm == 0) {
        return Warning::off;
    }
    if (!s.threshold || !s.reading || s.fault) {
        return Warning::unavailable;
    }
    if (s.reading->ppm < s.threshold->ppm) {
        return Warning::clear;
    }
    return s.streak >= confirming ? Warning::raised : Warning::pending;
}

enum class Sensor : std::uint8_t { starting, ok, fault };

[[nodiscard]] constexpr Sensor sensor(const Snapshot& s) {
    if (s.fault) {
        return Sensor::fault;
    }
    return s.reading ? Sensor::ok : Sensor::starting;
}

// The driver returns a float. Reject anything a 16-bit ppm cannot hold.
[[nodiscard]] inline std::optional<std::uint16_t> ppm_from(float co2) {
    if (!std::isfinite(co2) || co2 < 0.0f || co2 > 65535.0f) {
        return std::nullopt;
    }
    return static_cast<std::uint16_t>(std::lround(co2));
}

class Room {
public:
    explicit Room(Threshold threshold) : threshold_{threshold} {}

    // One call per fresh conversion. A low reading ends the streak at once.
    void record(std::uint16_t ppm, Millis at) {
        reading_ = Measurement{next_++, ppm, at};
        fault_.reset();
        const bool high = threshold_ && threshold_->ppm != 0 && ppm >= threshold_->ppm;
        streak_ = high ? static_cast<std::uint8_t>(streak_ < confirming ? streak_ + 1 : confirming) : 0;
        ++version_;
    }

    // A failure breaks the streak. The old reading and its time stay visible.
    void fail(Status status, Millis at) {
        streak_ = 0;
        if (fault_) {
            fault_->status = status;
            ++fault_->failures;
            fault_->retrying = false;
        } else {
            fault_ = Fault{status, at, 1, false};
        }
        ++version_;
    }

    // A new attempt only after a failure. The previous reading and fault stay.
    void retry() {
        if (fault_ && !fault_->retrying) {
            fault_->retrying = true;
            ++version_;
        }
    }

    // A different applied threshold starts a new streak with the next reading.
    // Reapplying the same value, or a rejected or unsaved edit, keeps it.
    void settle(Threshold threshold, LastChange change) {
        const bool same = threshold.has_value() == threshold_.has_value() &&
                          (!threshold || threshold->ppm == threshold_->ppm);
        if (!same) {
            streak_ = 0;
        }
        threshold_ = threshold;
        // Rejecting a later request cannot settle an earlier write.
        if (change.outcome == Outcome::saved) {
            persistence_uncertain_ = false;
        } else if (change.outcome == Outcome::uncertain) {
            persistence_uncertain_ = true;
        }
        change_ = change;
        ++version_;
    }

    [[nodiscard]] Snapshot snapshot() const {
        return {reading_, fault_, threshold_, change_, version_, persistence_uncertain_, streak_};
    }

private:
    std::optional<Measurement> reading_;
    std::optional<Fault> fault_;
    Threshold threshold_;
    LastChange change_{};
    std::uint32_t next_{1};
    std::uint32_t version_{1};
    bool persistence_uncertain_{};
    std::uint8_t streak_{};  // RAM only: a restart starts a new streak.
};

}  // namespace room
