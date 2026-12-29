#pragma once

#include <cstdint>
#include <expected>
#include <optional>
#include <type_traits>

namespace room {

inline constexpr std::uint16_t default_threshold_ppm = 1000;
inline constexpr std::uint16_t min_threshold_ppm = 400;
inline constexpr std::uint16_t max_threshold_ppm = 5000;
inline constexpr std::uint8_t warning_streak_required = 2;

[[nodiscard]] constexpr bool is_valid_threshold(std::uint16_t ppm) noexcept {
    return ppm == 0 || (ppm >= min_threshold_ppm && ppm <= max_threshold_ppm);
}

struct Reading {
    std::uint64_t time_ms{};
    std::uint16_t co2_ppm{};
    std::int32_t temp_mc{};
    std::int32_t rh_milli{};
};
static_assert(std::is_trivially_copyable_v<Reading>);

enum class SensorStatus : std::uint8_t {
    waiting = 0,
    ok = 1,
    fault = 2,
};

enum class ThresholdStatus : std::uint8_t {
    defaulted = 0,
    saved = 1,
    storage_error = 2,
    commit_uncertain = 3,
};

enum class WarningState : std::uint8_t {
    off = 0,
    on = 1,
    unavailable = 2,
};

enum class WriteError : std::uint8_t {
    out_of_range = 0,
    storage_failed = 1,
    commit_uncertain = 2,
};

struct ThresholdState {
    ThresholdStatus status{ThresholdStatus::defaulted};
    std::uint16_t ppm{default_threshold_ppm};
    int storage_error{0};
    std::uint16_t setting_revision{0};

    [[nodiscard]] constexpr bool is_confirmed() const noexcept {
        return status == ThresholdStatus::defaulted || status == ThresholdStatus::saved;
    }

    [[nodiscard]] constexpr bool is_enabled() const noexcept {
        return is_confirmed() && ppm != 0;
    }
};

struct Snapshot {
    std::uint32_t revision{0};
    std::uint32_t sample_sequence{0};
    std::optional<Reading> last_reading{};
    SensorStatus sensor_status{SensorStatus::waiting};
    int sensor_error{0};
    bool sensor_retrying{false};
    std::uint8_t high_streak{0};
    ThresholdState threshold{};

    // Warning requires warning_streak_required consecutive fresh conversions at or above
    // an enabled confirmed threshold. Sensor failure always yields unavailable even while
    // the previous reading remains visible.
    [[nodiscard]] constexpr WarningState warning() const noexcept {
        if (sensor_status != SensorStatus::ok || !last_reading.has_value()) {
            return WarningState::unavailable;
        }
        if (!threshold.is_confirmed()) {
            return WarningState::unavailable;
        }
        if (threshold.ppm == 0) {
            return WarningState::off;
        }
        return high_streak >= warning_streak_required ? WarningState::on : WarningState::off;
    }
};

// Portable classification of ESP-IDF NVS outcomes so host tests and firmware
// run the exact same two-step miss check and uncertain-commit logic.
enum class RawNvsStatus : std::uint8_t {
    ok = 0,
    not_found = 1,
    remove_failed = 2,
    other_error = 3,
};

struct RawNvsResult {
    RawNvsStatus kind{RawNvsStatus::ok};
    int code{0};
};

enum class RawNvsType : std::uint8_t {
    u16 = 0,
    other = 1,
};

struct SaveFailure {
    int code{0};
    bool uncertain{false};
};

struct NvsErrorCodes {
    int type_mismatch{0x1103};  // ESP_ERR_NVS_TYPE_MISMATCH
    int invalid_state{0x0103};  // ESP_ERR_INVALID_STATE
};

// ESP-IDF 6.1.1 reports ESP_ERR_NVS_NOT_FOUND for both an absent key and a key
// stored with a different type. A second probe confirms genuine absence.
template <typename OpenRo, typename GetU16, typename FindKey, typename Close>
[[nodiscard]] std::expected<std::optional<std::uint16_t>, int>
load_u16_with_type_check(OpenRo&& open_ro, GetU16&& get_u16, FindKey&& find_key,
                         Close&& close_handle, NvsErrorCodes codes = {}) {
    const RawNvsResult opened = open_ro();
    if (opened.kind == RawNvsStatus::not_found) {
        return std::nullopt;
    }
    if (opened.kind != RawNvsStatus::ok) {
        return std::unexpected(opened.code);
    }

    std::uint16_t saved{};
    const RawNvsResult read = get_u16(saved);
    if (read.kind == RawNvsStatus::ok) {
        close_handle();
        return saved;
    }
    if (read.kind != RawNvsStatus::not_found) {
        close_handle();
        return std::unexpected(read.code);
    }

    RawNvsType found_type{RawNvsType::other};
    const RawNvsResult probe = find_key(found_type);
    close_handle();
    if (probe.kind == RawNvsStatus::not_found) {
        return std::nullopt;
    }
    if (probe.kind != RawNvsStatus::ok) {
        return std::unexpected(probe.code);
    }
    if (found_type == RawNvsType::u16) {
        return std::unexpected(codes.invalid_state);
    }
    return std::unexpected(codes.type_mismatch);
}

// Persist one u16 value. Distinguishes pre-storage failures (storage unchanged)
// from uncertain commits (remove_failed or commit failure after set_u16).
template <typename OpenRw, typename SetU16, typename Commit, typename Close>
[[nodiscard]] std::expected<void, SaveFailure>
save_u16_durable(std::uint16_t value, OpenRw&& open_rw, SetU16&& set_u16,
                 Commit&& commit, Close&& close_handle) {
    const RawNvsResult opened = open_rw();
    if (opened.kind != RawNvsStatus::ok) {
        return std::unexpected(SaveFailure{opened.code, false});
    }

    const RawNvsResult written = set_u16(value);
    if (written.kind != RawNvsStatus::ok) {
        close_handle();
        const bool uncertain = (written.kind == RawNvsStatus::remove_failed);
        return std::unexpected(SaveFailure{written.code, uncertain});
    }

    const RawNvsResult committed = commit();
    close_handle();
    if (committed.kind != RawNvsStatus::ok) {
        return std::unexpected(SaveFailure{committed.code, true});
    }
    return {};
}

class ThresholdStore {
public:
    virtual ~ThresholdStore() = default;
    [[nodiscard]] virtual std::expected<std::optional<std::uint16_t>, int> load() = 0;
    [[nodiscard]] virtual std::expected<void, SaveFailure> save(std::uint16_t ppm) = 0;
};

struct RestoreFailure {
    int code{0};
};

// Single owner of classroom monitor state. Callers synchronize externally when
// shared across tasks and copy Snapshot under the lock before doing I/O.
class Monitor {
public:
    static constexpr int corrupt_value_error = 0x0103;  // ESP_ERR_INVALID_STATE

    [[nodiscard]] static constexpr std::expected<void, WriteError>
    validate_threshold(std::uint16_t ppm) noexcept {
        if (!is_valid_threshold(ppm)) {
            return std::unexpected(WriteError::out_of_range);
        }
        return {};
    }

    [[nodiscard]] std::expected<Snapshot, RestoreFailure>
    restore_threshold(ThresholdStore& store) {
        state_.high_streak = 0;
        const auto saved = store.load();
        if (!saved) {
            state_.threshold = ThresholdState{
                .status = ThresholdStatus::storage_error,
                .ppm = 0,
                .storage_error = saved.error(),
                .setting_revision = 0,
            };
            ++state_.revision;
            return std::unexpected(RestoreFailure{saved.error()});
        }
        if (!saved->has_value()) {
            state_.threshold = ThresholdState{
                .status = ThresholdStatus::defaulted,
                .ppm = default_threshold_ppm,
                .storage_error = 0,
                .setting_revision = 0,
            };
            ++state_.revision;
            return state_;
        }
        const std::uint16_t value = **saved;
        if (!is_valid_threshold(value)) {
            state_.threshold = ThresholdState{
                .status = ThresholdStatus::storage_error,
                .ppm = 0,
                .storage_error = corrupt_value_error,
                .setting_revision = 0,
            };
            ++state_.revision;
            return std::unexpected(RestoreFailure{corrupt_value_error});
        }
        state_.threshold = ThresholdState{
            .status = ThresholdStatus::saved,
            .ppm = value,
            .storage_error = 0,
            .setting_revision = 0,
        };
        ++state_.revision;
        return state_;
    }

    [[nodiscard]] Snapshot record_storage_init_error(int error_code) noexcept {
        state_.threshold = ThresholdState{
            .status = ThresholdStatus::storage_error,
            .ppm = 0,
            .storage_error = error_code,
            .setting_revision = 0,
        };
        state_.high_streak = 0;
        ++state_.revision;
        return state_;
    }

    // Apply a confirmed saved value immediately. Caller must have validated
    // the value and committed it to NVS first.
    // A confirmed change to a different threshold starts a new streak with the
    // next fresh measurement; reapplying the same threshold leaves the streak alone.
    [[nodiscard]] Snapshot commit_threshold(std::uint16_t ppm) noexcept {
        const bool same_threshold = state_.threshold.is_confirmed() && state_.threshold.ppm == ppm;
        const auto next_setting_rev = static_cast<std::uint16_t>(state_.threshold.setting_revision + 1U);
        state_.threshold = ThresholdState{
            .status = ThresholdStatus::saved,
            .ppm = ppm,
            .storage_error = 0,
            .setting_revision = next_setting_rev,
        };
        if (!same_threshold) {
            state_.high_streak = 0;
        }
        ++state_.revision;
        return state_;
    }

    // Record that a storage write failed after mutating flash (e.g., REMOVE_FAILED
    // or commit failure). Neither old nor new value can be asserted as durable.
    [[nodiscard]] Snapshot record_uncertain_commit(int error_code) noexcept {
        state_.threshold.status = ThresholdStatus::commit_uncertain;
        state_.threshold.ppm = 0;
        state_.threshold.storage_error = error_code;
        state_.high_streak = 0;
        ++state_.revision;
        return state_;
    }

    // Convenience single-threaded entry point combining validation, storage, and commit.
    [[nodiscard]] std::expected<Snapshot, WriteError>
    apply_threshold(std::uint16_t ppm, ThresholdStore& store) {
        if (const auto valid = validate_threshold(ppm); !valid) {
            return std::unexpected(valid.error());
        }
        const auto saved = store.save(ppm);
        if (!saved) {
            if (saved.error().uncertain) {
                (void)record_uncertain_commit(saved.error().code);
                return std::unexpected(WriteError::commit_uncertain);
            }
            return std::unexpected(WriteError::storage_failed);
        }
        return commit_threshold(ppm);
    }

    [[nodiscard]] Snapshot record_reading(Reading reading) noexcept {
        ++state_.sample_sequence;
        state_.last_reading = reading;
        state_.sensor_status = SensorStatus::ok;
        state_.sensor_error = 0;
        state_.sensor_retrying = false;
        if (state_.threshold.is_enabled() && reading.co2_ppm >= state_.threshold.ppm) {
            if (state_.high_streak < warning_streak_required) {
                ++state_.high_streak;
            }
        } else {
            state_.high_streak = 0;
        }
        ++state_.revision;
        return state_;
    }

    // Preserves last_reading and its original acquisition time_ms, while breaking any high streak.
    [[nodiscard]] Snapshot record_sensor_fault(int error_code) noexcept {
        state_.sensor_status = SensorStatus::fault;
        state_.sensor_error = error_code;
        state_.sensor_retrying = false;
        state_.high_streak = 0;
        ++state_.revision;
        return state_;
    }

    // Starting a retry must never clear an outstanding fault or overwrite last_reading.
    [[nodiscard]] Snapshot begin_sensor_retry() noexcept {
        state_.sensor_retrying = true;
        ++state_.revision;
        return state_;
    }

    [[nodiscard]] Snapshot snapshot() const noexcept {
        return state_;
    }

private:
    Snapshot state_{};
};

}  // namespace room
