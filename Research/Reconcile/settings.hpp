#pragma once

// Threshold rules and the save sequence. Portable: the store is a parameter.
//
// A Store provides:
//   std::expected<std::optional<std::uint16_t>, room::Status> read();
//       nullopt only when storage confirms the setting is absent.
//   settings::Save write(std::uint16_t ppm);
//       success only when the value was written and committed.

#include "room.hpp"

#include <algorithm>
#include <cstdint>
#include <expected>
#include <mutex>
#include <optional>

namespace settings {

inline constexpr std::uint16_t fallback = 1000;
inline constexpr std::uint16_t lowest = 400;
inline constexpr std::uint16_t highest = 5000;
// Same number as ESP_ERR_INVALID_STATE. The NVS adapter static_asserts it.
inline constexpr room::Status invalid_saved = 0x103;

[[nodiscard]] constexpr bool valid(std::uint32_t ppm) {
    return ppm == 0 || (ppm >= lowest && ppm <= highest);
}

using Stored = std::expected<std::optional<std::uint16_t>, room::Status>;

// Absence selects the fallback without writing it. A failed read stays a failure.
[[nodiscard]] constexpr room::Threshold resolve(const Stored& stored) {
    if (!stored) {
        return std::unexpected(stored.error());
    }
    if (!*stored) {
        return room::Setting{fallback, room::Origin::defaulted};
    }
    if (!valid(**stored)) {
        return std::unexpected(invalid_saved);
    }
    return room::Setting{**stored, room::Origin::saved};
}

// Boot: a failed storage initialization is reported like a failed read.
template<class Store>
[[nodiscard]] room::Threshold boot(room::Status initialized, Store& store) {
    if (initialized != 0) {
        return std::unexpected(initialized);
    }
    return resolve(store.read());
}

struct SaveError {
    room::Status status;
    bool may_have_written;
};
using Save = std::expected<void, SaveError>;

struct Change {
    room::Threshold threshold;  // What applies after this call.
    room::LastChange result;
};

// Preserve the applied value until a write succeeds. An immediate miss on
// a damaged page cannot tell us which value will return after a remount.
template<class Store>
[[nodiscard]] Change change(Store& store, std::uint32_t requested, const room::Threshold& current) {
    const auto shown = static_cast<std::uint16_t>(std::min<std::uint32_t>(requested, 0xFFFF));
    if (!valid(requested)) {
        return {current, {room::Outcome::rejected, shown, 0}};
    }
    const auto ppm = static_cast<std::uint16_t>(requested);
    if (const auto saved = store.write(ppm); !saved) {
        const auto [status, attempted] = saved.error();
        return {current, {attempted ? room::Outcome::uncertain : room::Outcome::not_saved, ppm, status}};
    }
    return {room::Setting{ppm, room::Origin::saved}, {room::Outcome::saved, ppm, 0}};
}

// The firmware's single state owner. Readers copy a snapshot under the lock and
// format after releasing it. One writer at a time changes the threshold, and
// storage I/O happens outside the state lock so sampling and viewers never wait on flash.
template<class Store>
class Monitor {
public:
    Monitor(Store& store, room::Threshold threshold) : store_{store}, room_{threshold} {}

    [[nodiscard]] room::Snapshot snapshot() const {
        const std::lock_guard lock{state_};
        return room_.snapshot();
    }

    void record(std::uint16_t ppm, room::Millis at) {
        const std::lock_guard lock{state_};
        room_.record(ppm, at);
    }

    void fail(room::Status status, room::Millis at) {
        const std::lock_guard lock{state_};
        room_.fail(status, at);
    }

    void retry() {
        const std::lock_guard lock{state_};
        room_.retry();
    }

    [[nodiscard]] room::LastChange change(std::uint32_t requested) {
        const std::lock_guard writing{writer_};
        const auto current = snapshot().threshold;
        const auto result = settings::change(store_, requested, current);
        const std::lock_guard lock{state_};
        room_.settle(result.threshold, result.result);
        return result.result;
    }

private:
    Store& store_;
    mutable std::mutex state_;
    std::mutex writer_;
    room::Room room_;
};

}  // namespace settings
