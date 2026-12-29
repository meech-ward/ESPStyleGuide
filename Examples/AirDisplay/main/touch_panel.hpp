#pragma once

#include "panel.hpp"
#include "touch_test.hpp"

namespace air::test {
struct Input {
    unsigned edges{};
    unsigned reads{};
    unsigned reports{};
    unsigned errors{};
    unsigned invalid{};
    bool low{};
    esp_err_t last_error{};
    std::array<std::uint8_t, 5> bytes{};
};

void listen();
[[nodiscard]] std::optional<Point> poll(Input& input);
void draw(const Frame& view, int top, Strip& output);
}  // namespace air::test

namespace air {
[[nodiscard]] esp_err_t render(const test::Frame&, std::uint32_t&);
}
