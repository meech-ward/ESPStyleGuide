#pragma once

#include <charconv>
#include <cstdint>
#include <expected>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>

// Decisions shared by the C6 firmware and the host checks. No ESP-IDF types.
// One task, or the firmware's mutex, must own a Monitor. The header does not lock.

namespace room {

inline constexpr int default_ppm = 1000;
inline constexpr int minimum_ppm = 400;
inline constexpr int maximum_ppm = 5000;

// Numeric values match ESP-IDF 6.1.1. main.cpp static_asserts them against the SDK.
inline constexpr int nvs_not_found = 0x1102;
inline constexpr int nvs_type_mismatch = 0x1103;
inline constexpr int invalid_state = 0x103;
inline constexpr int nvs_type_u16 = 0x02;
// A stored number outside the accepted set. Not an SDK status and not success.
inline constexpr int invalid_stored = 0x2201;

enum class Source { missing, saved };
enum class Warning { off, on, unavailable };
enum class Sensor { none, ok, fault };
enum class Save { committed, rejected, failed, uncertain };

// What a BLE write response is allowed to say. Success means the value was
// accepted and the device has since observed it in storage. It does not mean
// the central received the packet. rejected is a value the device refused
// before storage. not_saved covers a failed commit and an uncertain commit
// that a re-read could not confirm. The central discovers those by reading.
enum class WriteReply { success, rejected, not_saved };

struct Threshold {
    int ppm{};
    Source source{Source::missing};
    bool operator==(const Threshold&) const = default;
};

struct Reading {
    int ppm{};
    std::int64_t time_us{};
    bool operator==(const Reading&) const = default;
};

struct Snapshot {
    std::optional<Reading> last_good{};
    std::optional<int> fault{};
    Sensor sensor{Sensor::none};
    std::optional<Threshold> threshold{};
    std::optional<int> storage_error{};
    Warning warning{Warning::unavailable};
    std::uint32_t generation{};
    bool operator==(const Snapshot&) const = default;
};

struct Startup {
    bool start_sampling{true};
    bool start_ble{true};
    bool block_on_wifi{false};
};

inline constexpr Startup startup{};

struct Services {
    bool sampling{true};
    bool ble{true};
    bool block_on_wifi{false};
    constexpr bool operator==(const Services&) const = default;
};

struct KeyProbe {
    int status{nvs_not_found};
    int type{};
};

struct GetResult {
    int status{};
    int value{};
    KeyProbe probe{};
};

struct StoreReport {
    Save kind{Save::failed};
    std::optional<int> reread{};
    std::optional<int> reread_error{};
};

[[nodiscard]] constexpr bool acceptable(int ppm) {
    return ppm == 0 || (ppm >= minimum_ppm && ppm <= maximum_ppm);
}

[[nodiscard]] constexpr Services services_to_start() {
    return {.sampling = startup.start_sampling,
            .ble = startup.start_ble,
            .block_on_wifi = startup.block_on_wifi};
}

[[nodiscard]] constexpr WriteReply write_reply(Save save) {
    if (save == Save::committed) {
        return WriteReply::success;
    }
    if (save == Save::rejected) {
        return WriteReply::rejected;
    }
    return WriteReply::not_saved;
}

[[nodiscard]] constexpr bool reports_success(Save save) {
    return write_reply(save) == WriteReply::success;
}

// nvs_get_u16 then, only on NOT_FOUND, nvs_find_key. A second miss is absence.
// A different type is a mismatch. A u16 that appears only on the probe disagrees.
[[nodiscard]] inline std::expected<std::optional<int>, int> interpret_get(GetResult got) {
    if (got.status == 0) {
        return got.value;
    }
    if (got.status != nvs_not_found) {
        return std::unexpected(got.status);
    }
    if (got.probe.status == nvs_not_found) {
        return std::nullopt;
    }
    if (got.probe.status != 0) {
        return std::unexpected(got.probe.status);
    }
    if (got.probe.type != nvs_type_u16) {
        return std::unexpected(nvs_type_mismatch);
    }
    return std::unexpected(invalid_state);
}

// Opening the namespace is a separate step. A missing namespace is absence,
// the same policy as a missing key. Any other open error stays an error.
[[nodiscard]] inline std::expected<std::optional<int>, int> interpret_open(int open_status,
                                                                           const GetResult* got) {
    if (open_status == nvs_not_found) {
        return std::nullopt;
    }
    if (open_status != 0) {
        return std::unexpected(open_status);
    }
    if (!got) {
        return std::unexpected(invalid_state);
    }
    return interpret_get(*got);
}

// The caller supplies lookup(). A miss becomes 1,000 ppm and is not written.
// A failure is returned unchanged. A saved zero stays zero.
template <class Store>
[[nodiscard]] std::expected<Threshold, int> restore_threshold(Store& store) {
    const auto saved = store.lookup();
    if (!saved) {
        return std::unexpected(saved.error());
    }
    if (!saved->has_value()) {
        return Threshold{.ppm = default_ppm, .source = Source::missing};
    }
    if (!acceptable(**saved)) {
        return std::unexpected(invalid_stored);
    }
    return Threshold{.ppm = **saved, .source = Source::saved};
}

[[nodiscard]] inline std::optional<int> parse_threshold(std::string_view text) {
    while (!text.empty() &&
           (text.front() == ' ' || text.front() == '\n' || text.front() == '\r' || text.front() == '\t')) {
        text.remove_prefix(1);
    }
    while (!text.empty() &&
           (text.back() == ' ' || text.back() == '\n' || text.back() == '\r' || text.back() == '\t')) {
        text.remove_suffix(1);
    }
    if (text.empty()) {
        return std::nullopt;
    }
    int value{};
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), value);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size()) {
        return std::nullopt;
    }
    return value;
}

[[nodiscard]] constexpr Warning warning_for(Sensor sensor, const std::optional<Reading>& reading,
                                            const std::optional<Threshold>& threshold) {
    if (!threshold || sensor != Sensor::ok || !reading) {
        return Warning::unavailable;
    }
    if (threshold->ppm == 0) {
        return Warning::off;
    }
    return reading->ppm >= threshold->ppm ? Warning::on : Warning::off;
}

class Monitor {
  public:
    void boot(std::expected<Threshold, int> resolved) {
        reading_.reset();
        fault_.reset();
        sensor_ = Sensor::none;
        if (!resolved) {
            threshold_.reset();
            storage_error_ = resolved.error();
        } else {
            threshold_ = *resolved;
            storage_error_.reset();
        }
        bump();
    }

    // A retry must not clear the last good reading, its time, or the fault.
    void note_retry() {}

    void apply_fault(int code) {
        fault_ = code;
        sensor_ = Sensor::fault;
        bump();
    }

    void apply_reading(int ppm, std::int64_t time_us) {
        reading_ = Reading{.ppm = ppm, .time_us = time_us};
        fault_.reset();
        sensor_ = Sensor::ok;
        bump();
    }

    // Rejected and failed leave the confirmed threshold alone. Committed
    // replaces it immediately. Uncertain becomes committed only when a re-read
    // shows the requested value. Any other uncertain outcome is not success.
    [[nodiscard]] Save apply_save(int requested, StoreReport report) {
        if (!acceptable(requested) || report.kind == Save::rejected) {
            return Save::rejected;
        }
        if (report.kind == Save::failed) {
            return Save::failed;
        }
        if (report.kind == Save::committed) {
            adopt(requested);
            return Save::committed;
        }
        if (report.reread_error) {
            return Save::uncertain;
        }
        if (report.reread && *report.reread == requested && acceptable(*report.reread)) {
            adopt(requested);
            return Save::committed;
        }
        return Save::failed;
    }

    [[nodiscard]] Snapshot view() const {
        Snapshot snap;
        snap.last_good = reading_;
        snap.fault = fault_;
        snap.sensor = sensor_;
        snap.threshold = threshold_;
        snap.storage_error = storage_error_;
        snap.warning = warning_for(sensor_, reading_, threshold_);
        snap.generation = generation_;
        return snap;
    }

  private:
    void adopt(int ppm) {
        threshold_ = Threshold{.ppm = ppm, .source = Source::saved};
        storage_error_.reset();
        bump();
    }

    void bump() { ++generation_; }

    std::optional<Reading> reading_{};
    std::optional<int> fault_{};
    Sensor sensor_{Sensor::none};
    std::optional<Threshold> threshold_{};
    std::optional<int> storage_error_{};
    std::uint32_t generation_{};
};

struct Viewer {
    bool connected{false};
    std::optional<Snapshot> seen{};
    int missed{};
};

inline void viewer_connect(Viewer& viewer, const Monitor& monitor) {
    viewer.connected = true;
    viewer.seen = monitor.view();
}

inline void viewer_stall(Viewer& viewer) { viewer.connected = false; }

inline void deliver(Viewer& viewer, const Monitor& monitor) {
    if (!viewer.connected) {
        ++viewer.missed;
        return;
    }
    viewer.seen = monitor.view();
}

inline void viewer_recover(Viewer& viewer, const Monitor& monitor) { viewer_connect(viewer, monitor); }

[[nodiscard]] inline std::string format_snapshot(const Snapshot& snap) {
    std::string out;
    out.reserve(192);
    out += "generation=";
    out += std::to_string(snap.generation);
    out += "\nsensor=";
    out += snap.sensor == Sensor::ok ? "ok" : snap.sensor == Sensor::fault ? "fault" : "none";
    out += "\nco2=";
    if (snap.last_good) {
        out += std::to_string(snap.last_good->ppm);
    }
    out += "\ntime_us=";
    if (snap.last_good) {
        out += std::to_string(snap.last_good->time_us);
    }
    out += "\nfault=";
    if (snap.fault) {
        out += std::to_string(*snap.fault);
    }
    out += "\nthreshold=";
    if (snap.threshold) {
        out += std::to_string(snap.threshold->ppm);
    }
    out += "\nsource=";
    if (snap.storage_error) {
        out += "error";
    } else if (snap.threshold) {
        out += snap.threshold->source == Source::saved ? "saved" : "missing";
    }
    out += "\nstorage=";
    if (snap.storage_error) {
        out += std::to_string(*snap.storage_error);
    }
    out += "\nwarning=";
    out += snap.warning == Warning::on ? "on" : snap.warning == Warning::off ? "off" : "unavailable";
    out += '\n';
    return out;
}

[[nodiscard]] inline std::string snapshot_for_new_viewer(const Monitor& monitor) {
    return format_snapshot(monitor.view());
}

}  // namespace room
