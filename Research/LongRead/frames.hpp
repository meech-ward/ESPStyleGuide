#pragma once

#include "room.hpp"

#include <array>
#include <cstdint>
#include <expected>
#include <optional>
#include <string>
#include <string_view>

namespace fixture {

enum class Mode { original, full, moving, pinned };
struct Selection {
    std::string_view command;
    Mode mode;
};
inline constexpr std::array modes{
    Selection{"ORIGINAL", Mode::original},
    Selection{"FULL", Mode::full},
    Selection{"MOVING", Mode::moving},
    Selection{"PINNED", Mode::pinned},
};

[[nodiscard]] inline room::Monitor initial() {
    struct EmptyStore {
        std::expected<std::optional<int>, int> lookup() const { return std::nullopt; }
    } missing;

    room::Monitor monitor;
    monitor.boot(room::restore_threshold(missing));
    monitor.apply_reading(999, 10);
    return monitor;
}

inline void convert(room::Monitor& monitor) {
    monitor.apply_reading(1000, 20);
}

// The probe supports one connection and one ATT bearer. The caller serializes
// reads and USB commands. A new offset-zero read starts a new snapshot.
struct Session {
    Selection selected{modes.front()};
    room::Monitor monitor{initial()};
    std::string pinned{};
    bool converted{};

    [[nodiscard]] std::string_view read(std::uint16_t offset) {
        if (selected.mode != Mode::pinned || offset == 0) {
            pinned = room::snapshot_for_new_viewer(monitor);
        }
        return pinned;
    }

    void sent(std::uint16_t offset) {
        if (offset == 0 && !converted &&
            (selected.mode == Mode::moving || selected.mode == Mode::pinned)) {
            convert(monitor);
            converted = true;
        }
    }
};

}  // namespace fixture
