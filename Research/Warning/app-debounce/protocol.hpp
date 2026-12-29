#pragma once

#include "model.hpp"

#include <array>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <expected>
#include <span>
#include <string_view>

namespace room::protocol {

// ATT application error codes (Bluetooth Core Spec Vol 3 Part F: 0x80..0x9F).
inline constexpr int att_out_of_range = 0x80;
inline constexpr int att_storage_failed = 0x81;
inline constexpr int att_commit_uncertain = 0x82;

inline constexpr std::size_t ble_write_size = 2;
inline constexpr std::size_t ble_read_size = 10;

inline constexpr std::uint8_t flag_threshold_enabled = 0x01;
inline constexpr std::uint8_t flag_warning_on = 0x02;
inline constexpr std::uint8_t flag_warning_available = 0x04;
inline constexpr std::uint8_t flag_sensor_fault = 0x08;
inline constexpr std::uint8_t flag_has_reading = 0x10;
inline constexpr std::uint8_t flag_sensor_retrying = 0x20;
inline constexpr std::uint8_t flag_high_streak_pending = 0x40;

enum class DecodeError : std::uint8_t {
    invalid_length = 0,
    invalid_status = 1,
};

enum class FormatError : std::uint8_t {
    buffer_too_small = 0,
};

using BleWritePayload = std::array<std::uint8_t, ble_write_size>;
using BleReadPayload = std::array<std::uint8_t, ble_read_size>;

struct BleDecodedStatus {
    ThresholdStatus status{ThresholdStatus::defaulted};
    std::uint8_t flags{0};
    std::uint16_t threshold_ppm{0};
    std::int32_t storage_error{0};
    std::uint16_t setting_revision{0};
};

[[nodiscard]] constexpr BleWritePayload encode_threshold_write(std::uint16_t ppm) noexcept {
    return {
        static_cast<std::uint8_t>(ppm & 0xFFU),
        static_cast<std::uint8_t>((ppm >> 8U) & 0xFFU),
    };
}

[[nodiscard]] constexpr std::expected<std::uint16_t, DecodeError>
decode_threshold_write(std::span<const std::uint8_t> bytes) noexcept {
    if (bytes.size() != ble_write_size) {
        return std::unexpected(DecodeError::invalid_length);
    }
    return static_cast<std::uint16_t>(
        static_cast<std::uint16_t>(bytes[0]) |
        (static_cast<std::uint16_t>(bytes[1]) << 8U));
}

[[nodiscard]] constexpr BleReadPayload encode_ble_status(const Snapshot& snap) noexcept {
    std::uint8_t flags = 0;
    if (snap.threshold.is_enabled()) {
        flags |= flag_threshold_enabled;
    }
    const auto warn = snap.warning();
    if (warn == WarningState::on) {
        flags |= flag_warning_on;
    }
    if (warn != WarningState::unavailable) {
        flags |= flag_warning_available;
    }
    if (snap.sensor_status == SensorStatus::fault) {
        flags |= flag_sensor_fault;
    }
    if (snap.last_reading.has_value()) {
        flags |= flag_has_reading;
    }
    if (snap.sensor_retrying) {
        flags |= flag_sensor_retrying;
    }
    if (snap.high_streak == 1 && snap.warning() == WarningState::off) {
        flags |= flag_high_streak_pending;
    }

    const std::uint16_t ppm = snap.threshold.is_confirmed() ? snap.threshold.ppm : 0;
    const auto err_bits = static_cast<std::uint32_t>(static_cast<std::int32_t>(snap.threshold.storage_error));
    const std::uint16_t rev = snap.threshold.setting_revision;

    return {
        static_cast<std::uint8_t>(snap.threshold.status),
        flags,
        static_cast<std::uint8_t>(ppm & 0xFFU),
        static_cast<std::uint8_t>((ppm >> 8U) & 0xFFU),
        static_cast<std::uint8_t>(err_bits & 0xFFU),
        static_cast<std::uint8_t>((err_bits >> 8U) & 0xFFU),
        static_cast<std::uint8_t>((err_bits >> 16U) & 0xFFU),
        static_cast<std::uint8_t>((err_bits >> 24U) & 0xFFU),
        static_cast<std::uint8_t>(rev & 0xFFU),
        static_cast<std::uint8_t>((rev >> 8U) & 0xFFU),
    };
}

[[nodiscard]] constexpr std::expected<BleDecodedStatus, DecodeError>
decode_ble_status(std::span<const std::uint8_t> bytes) noexcept {
    if (bytes.size() != ble_read_size) {
        return std::unexpected(DecodeError::invalid_length);
    }
    if (bytes[0] > static_cast<std::uint8_t>(ThresholdStatus::commit_uncertain)) {
        return std::unexpected(DecodeError::invalid_status);
    }
    const std::uint16_t ppm = static_cast<std::uint16_t>(
        static_cast<std::uint16_t>(bytes[2]) |
        (static_cast<std::uint16_t>(bytes[3]) << 8U));
    const std::uint32_t err_bits =
        static_cast<std::uint32_t>(bytes[4]) |
        (static_cast<std::uint32_t>(bytes[5]) << 8U) |
        (static_cast<std::uint32_t>(bytes[6]) << 16U) |
        (static_cast<std::uint32_t>(bytes[7]) << 24U);
    const std::uint16_t rev = static_cast<std::uint16_t>(
        static_cast<std::uint16_t>(bytes[8]) |
        (static_cast<std::uint16_t>(bytes[9]) << 8U));
    return BleDecodedStatus{
        .status = static_cast<ThresholdStatus>(bytes[0]),
        .flags = bytes[1],
        .threshold_ppm = ppm,
        .storage_error = static_cast<std::int32_t>(err_bits),
        .setting_revision = rev,
    };
}

[[nodiscard]] constexpr int att_error_for(WriteError error) noexcept {
    switch (error) {
        case WriteError::out_of_range: return att_out_of_range;
        case WriteError::storage_failed: return att_storage_failed;
        case WriteError::commit_uncertain: return att_commit_uncertain;
    }
    return att_storage_failed;
}

[[nodiscard]] constexpr std::string_view sensor_status_name(SensorStatus status) noexcept {
    switch (status) {
        case SensorStatus::waiting: return "waiting";
        case SensorStatus::ok: return "ok";
        case SensorStatus::fault: return "fault";
    }
    return "fault";
}

[[nodiscard]] constexpr std::string_view threshold_status_name(ThresholdStatus status) noexcept {
    switch (status) {
        case ThresholdStatus::defaulted: return "default";
        case ThresholdStatus::saved: return "saved";
        case ThresholdStatus::storage_error: return "storage_error";
        case ThresholdStatus::commit_uncertain: return "commit_uncertain";
    }
    return "storage_error";
}

[[nodiscard]] constexpr std::string_view warning_state_name(WarningState state) noexcept {
    switch (state) {
        case WarningState::off: return "off";
        case WarningState::on: return "on";
        case WarningState::unavailable: return "unavailable";
    }
    return "unavailable";
}

namespace detail {

class BoundedWriter {
public:
    explicit BoundedWriter(std::span<char> buffer) noexcept
        : ptr_(buffer.data()), end_(buffer.data() + buffer.size()), start_(buffer.data()) {}

    bool append(std::string_view text) noexcept {
        if (!ok_ || static_cast<std::size_t>(end_ - ptr_) < text.size()) {
            ok_ = false;
            return false;
        }
        if (!text.empty()) {
            std::memcpy(ptr_, text.data(), text.size());
            ptr_ += text.size();
        }
        return true;
    }

    template <typename Int>
    bool append_int(Int value) noexcept {
        if (!ok_) {
            return false;
        }
        const auto res = std::to_chars(ptr_, end_, value);
        if (res.ec != std::errc{}) {
            ok_ = false;
            return false;
        }
        ptr_ = res.ptr;
        return true;
    }

    bool append_bool(bool value) noexcept {
        return append(value ? "true" : "false");
    }

    [[nodiscard]] bool ok() const noexcept { return ok_; }
    [[nodiscard]] std::size_t size() const noexcept { return static_cast<std::size_t>(ptr_ - start_); }

private:
    char* ptr_;
    char* end_;
    char* start_;
    bool ok_{true};
};

}  // namespace detail

// Format a Snapshot as a compact JSON text frame into caller-owned storage.
// Does not null-terminate unless caller reserves a byte; returns exact byte count.
[[nodiscard]] inline std::expected<std::size_t, FormatError>
format_snapshot_json(const Snapshot& snap, std::uint64_t now_ms, std::span<char> out) noexcept {
    detail::BoundedWriter w{out};
    w.append("{\"revision\":");
    w.append_int(snap.revision);
    w.append(",\"sample_sequence\":");
    w.append_int(snap.sample_sequence);

    if (snap.last_reading.has_value()) {
        const auto& r = *snap.last_reading;
        const std::uint64_t age_ms = now_ms >= r.time_ms ? now_ms - r.time_ms : 0;
        w.append(",\"co2_ppm\":");
        w.append_int(r.co2_ppm);
        w.append(",\"reading_time_ms\":");
        w.append_int(r.time_ms);
        w.append(",\"age_ms\":");
        w.append_int(age_ms);
    } else {
        w.append(",\"co2_ppm\":null,\"reading_time_ms\":null,\"age_ms\":null");
    }

    w.append(",\"sensor_status\":\"");
    w.append(sensor_status_name(snap.sensor_status));
    w.append("\",\"sensor_error\":");
    w.append_int(snap.sensor_error);
    w.append(",\"sensor_retrying\":");
    w.append_bool(snap.sensor_retrying);

    if (snap.threshold.is_confirmed()) {
        w.append(",\"threshold_ppm\":");
        w.append_int(snap.threshold.ppm);
    } else {
        w.append(",\"threshold_ppm\":null");
    }
    w.append(",\"threshold_status\":\"");
    w.append(threshold_status_name(snap.threshold.status));
    w.append("\",\"storage_error\":");
    w.append_int(snap.threshold.storage_error);
    w.append(",\"setting_revision\":");
    w.append_int(snap.threshold.setting_revision);
    w.append(",\"high_streak\":");
    w.append_int(static_cast<unsigned>(snap.high_streak));
    w.append(",\"warning\":\"");
    w.append(warning_state_name(snap.warning()));
    w.append("\"}");

    if (!w.ok()) {
        return std::unexpected(FormatError::buffer_too_small);
    }
    return w.size();
}

}  // namespace room::protocol
