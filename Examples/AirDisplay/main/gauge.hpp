#pragma once

#include "reading.hpp"
#include <array>

namespace air {
constexpr int width = 240;
constexpr int rows = 10;
using Strip = std::array<std::uint16_t, width * rows>;

struct View {
    Page page;
    State state;
    std::optional<Sample> sample;
    unsigned age_s;
    bool operator==(const View&) const = default;
};

[[nodiscard]] inline View make_view(const Snapshot& data, Page page, std::uint64_t now_ms) {
    return {page, data.state(now_ms), data.sample, data.sample ? static_cast<unsigned>(data.age(now_ms) / 1000) : 0};
}

void draw(const View& view, int top, Strip& output);
[[nodiscard]] const char* label(State state);
}  // namespace air
