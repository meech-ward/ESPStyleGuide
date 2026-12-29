#pragma once

#include <cstdint>
#include <expected>

namespace display {

enum class Source : std::uint8_t { panel, web };

struct Edit {
    Source source;
    int percent;
};

struct Snapshot {
    std::uint8_t percent{50};
};

enum class Error : std::uint8_t { range };
using Result = std::expected<void, Error>;

[[nodiscard]] inline Result apply(Snapshot& state, Edit edit) {
    if (edit.percent < 0 || edit.percent > 100) {
        return std::unexpected(Error::range);
    }
    state.percent = static_cast<std::uint8_t>(edit.percent);
    return {};
}

}  // namespace display
