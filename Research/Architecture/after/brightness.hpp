#pragma once

#include <cstdint>
#include <expected>

namespace display {

enum class Source : std::uint8_t { panel, web };

struct Edit {
    Source source;
    int percent;
    std::uint32_t shown_revision{};
};

struct Snapshot {
    std::uint8_t percent{50};
    std::uint32_t revision{};
};

enum class Error : std::uint8_t { range, stale, exhausted };
using Result = std::expected<void, Error>;

[[nodiscard]] inline Result apply(Snapshot& state, Edit edit) {
    if (edit.percent < 0 || edit.percent > 100) {
        return std::unexpected(Error::range);
    }
    if (edit.source == Source::web && edit.shown_revision != state.revision) {
        return std::unexpected(Error::stale);
    }
    if (edit.percent == state.percent) {
        return {};
    }
    if (state.revision == UINT32_MAX) {
        return std::unexpected(Error::exhausted);
    }
    state.percent = static_cast<std::uint8_t>(edit.percent);
    ++state.revision;
    return {};
}

}  // namespace display
